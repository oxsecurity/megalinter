#!/usr/bin/env bash
# Install the native git hooks in a new repository, then commit with real linters
# Called by .github/workflows/test-native.yml, with a folder to create
set -euo pipefail

folder="$1"
mkdir -p "${folder}/repo"
cd "${folder}/repo"
MEGALINTER_HOME="$(cd .. && pwd)/home"
if command -v cygpath >/dev/null; then
  MEGALINTER_HOME="$(cygpath -m "${MEGALINTER_HOME}")"
fi
export MEGALINTER_HOME

fail() {
  echo "FAILED: $1"
  cat ../output.txt
  exit 1
}

git init -q
git config user.name "Test"
git config user.email "test@example.com"
git config core.autocrlf false
printf 'NATIVE_LINTERS: [PYTHON_BLACK, PYTHON_RUFF, PYTHON_PYLINT]\nENABLE_LINTERS: [PYTHON_BLACK, PYTHON_RUFF, PYTHON_PYLINT]\n' >.mega-linter.yml
megalinter install-hooks --runtimes auto </dev/null

echo "== The fix of black is in the commit, pylint waits for the approval"
printf 'x=1\n' >a.py
git add .
git commit -m "first" >../output.txt 2>&1 || fail "the commit should succeed"
grep -q "Not run: PYTHON_PYLINT" ../output.txt || fail "pylint should wait for the approval"
[ "$(git show HEAD:a.py)" = "x = 1" ] || fail "the commit should contain the fix"
[ -z "$(git status --porcelain)" ] || fail "the working tree should be clean, without reports"

echo "== Unstaged changes are kept"
printf 'x = 2\n' >a.py
git add .
printf 'x = 2\ny=3\n' >a.py
git commit -m "second" >../output.txt 2>&1 || fail "only the staged content should be checked"
[ "$(git show HEAD:a.py)" = "x = 2" ] || fail "the commit should contain the staged content"
[ "$(cat a.py)" = "$(printf 'x = 2\ny=3')" ] || fail "the unstaged change should be kept"

# Found by ruff: the errors of a formatter (black) do not block by default
echo "== An error stops the commit"
printf 'def broken(:\n' >a.py
git add .
if git commit -m "third" >../output.txt 2>&1; then
  fail "the commit should be stopped"
fi

megalinter uninstall-hooks
[ ! -e .git/hooks/pre-commit ] || fail "the hook should be removed"
echo "OK"
