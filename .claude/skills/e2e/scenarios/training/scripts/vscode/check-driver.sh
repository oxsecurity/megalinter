#!/usr/bin/env bash
# Checks the VS Code driver on a learner clone, in the walk's own steps, without changing the clone:
# start, reset, ask (end of turn), a question and its answer, open with a revealed line, locate, shots.
# Run it after an update of VS Code or of the Claude Code extension, then look at every screenshot.
#   check-driver.sh <learner clone> [out dir]
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
clone="${1:?usage: check-driver.sh <learner clone> [out dir]}"
out="${2:-${TMPDIR:-/tmp}/megalinter-e2e-vscode-check}"
mkdir -p "$out"
drive() { node "$here/drive.mjs" "$@"; }
failures=0
# .mega-linter.yml exists from Lab 1.3 on: before, the README
file=README.md text="Patchwork" line=1
if [ -f "$clone/.mega-linter.yml" ]; then
  file=.mega-linter.yml text="MEGALINTER_FLAVOR:" line=7
fi
check() {
  local expected="$1" actual="$2" step="$3"
  if [ "$actual" = "$expected" ]; then
    echo "OK    $step"
  else
    echo "FAIL  $step (exit $actual, expected $expected)"
    failures=$((failures + 1))
  fi
}

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$here/vscode.ps1")" start -Folder "$(cygpath -w "$clone")" || exit 1

drive reset "$file" >"$out/reset.json"
check 0 $? "reset: $file left, a new Claude Code session right"
drive ask "Which MegaLinter skills do you have?" --timeout 300 >"$out/skills.json"
check 0 $? "ask: the turn ended"
drive shot "$out/skills.png" >/dev/null
drive shot "$out/skills-panel.png" --clip panel >/dev/null

drive ask "Use your AskUserQuestion tool to ask me one question, which color I prefer, with the options Red and Blue. Change nothing." --timeout 300 >"$out/question.json"
check 10 $? "ask: the agent's question is returned"
drive shot "$out/question.png" --clip panel >/dev/null
drive answer "Blue" --timeout 300 >"$out/answer.json"
check 0 $? "answer: the option is picked and the turn ended"
drive shot "$out/answered.png" --clip panel >/dev/null

drive open "$file" --line "$line" >/dev/null
drive locate "$file" "$text" --clip editor >"$out/locate.json"
check 0 $? "locate: the key's box on the screenshot"
grep -q '"found": [1-9]' "$out/locate.json"
check 0 $? "locate: $text found on screen"
drive shot "$out/editor.png" --clip editor >/dev/null

drive transcript >"$out/transcript.txt"
check 0 $? "transcript"

# One fresh session left open for the walk
drive reset "$file" >/dev/null
echo "Screenshots to look at: $out/*.png"
exit "$failures"
