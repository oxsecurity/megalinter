# shellcheck shell=bash
# Sourced by Claude Code before each Bash command: a learner has no global mega-linter-runner
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | while IFS= read -r d; do { [ -e "$d/mega-linter-runner" ] || [ -e "$d/mega-linter-runner.cmd" ]; } || printf '%s:' "$d"; done)"
export PATH="${PATH%:}"
