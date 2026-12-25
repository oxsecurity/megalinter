#!/usr/bin/env bash
# Helpers of the native mode end-to-end tests, sourced by the test_native_*.sh scripts

fail() {
  echo "FAILED: $1"
  cat "${root}/output.txt"
  exit 1
}

# New folder, with its own MEGALINTER_HOME and git configuration
prepare() {
  mkdir -p "$1"
  root="$(cd "$1" && pwd)"
  if command -v cygpath >/dev/null; then
    root="$(cygpath -m "${root}")"
  fi
  touch "${root}/output.txt"
  export MEGALINTER_HOME="${root}/home"
  export GIT_CONFIG_GLOBAL="${root}/gitconfig"
  git config --global user.name "Test"
  git config --global user.email "test@example.com"
  git config --global core.autocrlf false
  git config --global init.defaultBranch main
}

# Run a command, with its output in output.txt
run() {
  "$@" >"${root}/output.txt" 2>&1 </dev/null
}

output_has() {
  grep -qF -- "$1" "${root}/output.txt" || fail "the output should contain: $1"
}

output_has_not() {
  if grep -qF -- "$1" "${root}/output.txt"; then
    fail "the output should not contain: $1"
  fi
}

# The answer is typed in a terminal, that Python can not simulate on Windows
approve() {
  if [ "${OS:-}" = "Windows_NT" ]; then
    run python -I -c "from megalinter.native import approval as a; from megalinter.native.context import megalinter_home; a.approve(megalinter_home(), '.', a.compute_fingerprint('.'))" || fail "the approval should succeed"
  else
    printf 'y\n' | python -I -c "import os, pty, sys; sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))" megalinter approve-repo >"${root}/output.txt" 2>&1 || fail "the approval should succeed"
    output_has "Approved."
  fi
}
