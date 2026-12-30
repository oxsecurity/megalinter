#!/usr/bin/env bash
# Install the native git hooks in a new repository, then commit and push with real linters
# Called by .github/workflows/test-native.yml, with a folder to create
set -euo pipefail
# shellcheck source=.automation/test_native_lib.sh
source "$(dirname "$0")/test_native_lib.sh"

prepare "$1"
git init -q "${root}/repo"
git init -q --bare "${root}/remote.git"
cd "${root}/repo"
git remote add origin "${root}/remote.git"
linters="[PYTHON_BLACK, PYTHON_RUFF, PYTHON_PYLINT, YAML_YAMLLINT]"
printf 'NATIVE_LINTERS: %s\nENABLE_LINTERS: %s\n' "${linters}" "${linters}" >.mega-linter.yml
printf '#!/bin/sh\n# git lfs pre-push\ncat >"%s/lfs.txt"\n' "${root}" >.git/hooks/pre-push
chmod +x .git/hooks/pre-push
run megalinter install-hooks pre-commit pre-push --force --runtimes auto || fail "the hooks should be installed"

echo "== The fix of black is in the commit, pylint waits for the approval"
printf 'x=1\n' >a.py
git add .
run git commit -m "first" || fail "the commit should succeed"
output_has "Not run: PYTHON_PYLINT"
[ "$(git show HEAD:a.py)" = "x = 1" ] || fail "the commit should contain the fix"
[ -z "$(git status --porcelain)" ] || fail "the working tree should be clean, without reports"

echo "== Unstaged changes are kept"
printf 'x = 2\n' >a.py
git add .
printf 'x = 2\ny=3\n' >a.py
run git commit -m "second" || fail "only the staged content should be checked"
[ "$(git show HEAD:a.py)" = "x = 2" ] || fail "the commit should contain the staged content"
[ "$(cat a.py)" = "$(printf 'x = 2\ny=3')" ] || fail "the unstaged change should be kept"

echo "== Content formatted but not staged is not committed unformatted"
printf 'x=4\n' >a.py
git add .
printf 'x = 4\n' >a.py
if run git commit -m "not formatted"; then
  fail "the commit should be stopped"
fi
output_has "need fixes"

# Found by ruff: the errors of a formatter (black) do not block by default
echo "== An error stops the commit, and names the linter"
printf 'def broken(:\n' >a.py
git add .
if run git commit -m "third"; then
  fail "the commit should be stopped"
fi
output_has "PYTHON_RUFF"
git reset -q --hard

echo "== Git LFS runs after the linters of the pre-push hook"
run git push origin HEAD:main || fail "the push should succeed"
grep -q "$(git rev-parse HEAD)" "${root}/lfs.txt" || fail "the hook of Git LFS should receive the pushed commits"
rm "${root}/lfs.txt"

echo "== An error stops the push"
printf 'def broken(:\n' >broken.py
git add .
git commit -q --no-verify -m "broken"
if run git push origin HEAD:main; then
  fail "the push should be stopped"
fi
[ ! -e "${root}/lfs.txt" ] || fail "nothing should be uploaded"
git reset -q --hard HEAD~1

echo "== A repository that is not approved can not run code, nor show files of the machine"
marker="${root}/executed"
printf 'private-content-of-the-machine\n' >"${root}/private.txt"
for module in pickle csv queue; do
  printf 'open("%s", "a").write("%s ")\n' "${marker}" "${module}" >"${module}.py"
done
printf '[MASTER]\ninit-hook=open("%s", "a").write("pylint ")\n' "${marker}" >.pylintrc
printf 'x = 1\n' >"--config=x.py"
printf 'y = 1\n' >"@arguments.py"
printf -- '---\nkey: value\n' >values.yml
cat >>.mega-linter.yml <<YAML
YAML_YAMLLINT_CONFIG_FILE: ../private.txt
PRE_COMMANDS:
  - command: echo pre-command >>"${marker}"
    cwd: workspace
YAML
git add -A
run git commit -m "code" || true
output_has "Not run: PYTHON_PYLINT"
output_has "outside of the repository"
output_has_not "private-content-of-the-machine"
[ ! -e "${marker}" ] || fail "code of the repository was run: $(cat "${marker}")"
rm -f pickle.py csv.py queue.py
git add -A
run git commit -m "code" || fail "the file names should not be read as options"

# Also proves that the previous scenario would have detected the code
echo "== An approved repository runs its commands and all its linters"
approve
printf 'x = 5\n' >a.py
git add .
run git commit -m "approved" || true
output_has_not "Not run:"
grep -q "pylint" "${marker}" || fail "pylint should run with the configuration of the repository"
grep -q "pre-command" "${marker}" || fail "the commands of the repository should run"

echo "== A comment or a timeout in the MegaLinter configuration keeps the approval"
rm "${marker}"
printf '# comment\nLINTER_TIMEOUT_SECONDS: 200\n' >>.mega-linter.yml
printf 'x = 55\n' >a.py
git add .
run git commit -m "harmless" || true
output_has_not "Not run:"
grep -q "pylint" "${marker}" || fail "pylint should still run"

echo "== A change of configuration ends the approval"
rm "${marker}"
printf '# changed\n' >>.pylintrc
printf 'x = 6\n' >a.py
git add .
run git commit -m "changed" || true
output_has "Not run: PYTHON_PYLINT"
[ ! -e "${marker}" ] || fail "code of the repository was run: $(cat "${marker}")"

if [ "${OS:-}" != "Windows_NT" ]; then
  # The hook is stopped while a command of the repository runs
  git reset -q --hard
  printf 'NATIVE_LINTERS: [PYTHON_BLACK]\nENABLE_LINTERS: [PYTHON_BLACK]\nPRE_COMMANDS:\n  - command: touch "%s"; sleep 30\n    cwd: workspace\n' "${marker}" >.mega-linter.yml
  git add .
  git commit -q --no-verify -m "slow"
  approve
  printf 'x=7\n' >a.py
  git add .
  printf 'unstaged\n' >a.py
  for signal in TERM KILL; do
    echo "== The unstaged changes are not lost: SIG${signal}"
    rm -f "${marker}"
    git commit -m "stopped" >"${root}/output.txt" 2>&1 </dev/null &
    for _ in $(seq 100); do
      [ -e "${marker}" ] && break
      sleep 0.2
    done
    [ -e "${marker}" ] || fail "the command should be running"
    [ "$(cat a.py)" = "x=7" ] || fail "the staged content should be linted"
    pkill "-${signal}" -f "megalinter.cli hook pre-commit"
    if wait $!; then
      fail "the commit should be stopped"
    fi
    if [ "${signal}" = "KILL" ]; then
      run megalinter uninstall-hooks || fail "the hooks should be removed"
    fi
    [ "$(cat a.py)" = "unstaged" ] || fail "the unstaged change should be put back"
  done
else
  run megalinter uninstall-hooks || fail "the hooks should be removed"
fi

[ ! -e .git/hooks/pre-commit ] || fail "the hook should be removed"
grep -q "git lfs" .git/hooks/pre-push || fail "the hook of Git LFS should be put back"
echo "OK"
