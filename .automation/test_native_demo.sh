#!/usr/bin/env bash
# Use native mode and its git hooks on a real repository: oxsecurity/megalinter-demo
# Called by .github/workflows/test-native.yml, with a folder to create
set -euo pipefail
# shellcheck source=.automation/test_native_lib.sh
source "$(dirname "$0")/test_native_lib.sh"

# Exact commits: what is pushed to the demo repository never changes the result of this test
clean_commit=b5bc7706016646209f24007aea25cf6ea701824b
errors_commit=99844f515015284045f396f2b0eac7321b490061 # Pull request with deliberate errors

prepare "$1"
git init -q "${root}/demo"
cd "${root}/demo"
git fetch -q https://github.com/oxsecurity/megalinter-demo "${clean_commit}" "${errors_commit}"
git checkout -q -b main "${clean_commit}"

# check_errors <report> <linter=number of errors>...
check_errors() {
  python -I - "$@" <<'PYTHON' || fail "the errors are not the expected ones"
import json, sys

with open(sys.argv[1], encoding="utf-8") as file:
    found = {x["name"]: x["total_number_errors"] for x in json.load(file)["linters"]}
expected = {k: int(v) for k, v in (x.split("=") for x in sys.argv[2:])}
print("Found:", found)
wrong = {k: (found.get(k), v) for k, v in expected.items() if found.get(k) != v}
if wrong:
    sys.exit(f"Different (found, expected): {wrong}")
PYTHON
}

echo "== Clean branch: no error"
run megalinter install-linters --runtimes auto || fail "the linters should be installed"
run megalinter run --json || fail "the run should succeed"
check_errors megalinter-reports/mega-linter-report.json DOCKERFILE_HADOLINT=0 \
  MARKDOWN_MARKDOWNLINT=0 PYTHON_BANDIT=0 PYTHON_RUFF=0 YAML_YAMLLINT=0

# yamllint: the Docker job only checks the 2 changed files, without the warning of the workflow
echo "== Branch with errors: the same ones as its Docker job"
git checkout -q -b errors "${errors_commit}"
run megalinter install-linters --runtimes auto || fail "the linters should be installed"
if APPLY_FIXES=none run megalinter run --json; then
  fail "the run should fail"
fi
check_errors megalinter-reports/mega-linter-report.json BASH_SHELLCHECK=1 BASH_SHFMT=0 \
  DOCKERFILE_HADOLINT=3 MARKDOWN_MARKDOWNLINT=1 PYTHON_BANDIT=2 PYTHON_BLACK=1 \
  PYTHON_ISORT=0 PYTHON_RUFF=1 REPOSITORY_BETTERLEAKS=0 SPELL_TYPOS=2 YAML_YAMLLINT=3
[ -z "$(git status --porcelain)" ] || fail "the sources should not be modified"

echo "== Commit: the fixes are added, the other linters wait for the approval"
git checkout -q main
run megalinter install-hooks pre-commit pre-push --runtimes auto || fail "the hooks should be installed"
printf 'import os\n\nVALUE = 1\n' >app/values.py
git add .
run git commit -m "fixed" || fail "the commit should succeed"
output_has "Not run:"
output_has "PYTHON_BANDIT"
[ "$(git show HEAD:app/values.py | grep -c import)" = "0" ] || fail "ruff should remove the unused import"
[ -z "$(git status --porcelain)" ] || fail "the working tree should be clean"

echo "== Approved: all the linters check the commit"
approve
printf 'import subprocess\n\n\ndef call(command):\n    subprocess.call(command, shell=True)\n' >app/calls.py
git add .
if run git commit -m "bandit"; then
  fail "bandit should stop the commit"
fi
output_has_not "Not run:"
output_has "PYTHON_BANDIT"
git reset -q --hard

echo "== Push: the whole repository is checked"
git init -q --bare "${root}/remote.git"
run git push "${root}/remote.git" main || fail "the push of the clean branch should succeed"
git checkout -q errors
if run git push "${root}/remote.git" errors; then
  fail "the push of the branch with errors should be stopped"
fi
output_has "BASH_SHELLCHECK"
[ -z "$(git status --porcelain)" ] || fail "the sources should not be modified by a push"
echo "OK"
