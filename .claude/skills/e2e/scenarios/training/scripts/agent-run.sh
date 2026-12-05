#!/usr/bin/env bash
# Sends one prompt, verbatim, to a headless coding agent in the learner's clone
#   agent-run.sh <prompt-file> [agent]     (agent defaults to $E2E_AGENT)
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
prompt_file="${1:?usage: agent-run.sh <prompt-file> [agent]}"
agent="${2:-$E2E_AGENT}"
prompt="$(cat "$prompt_file")"
mkdir -p "$REPORT_DIR/agent-logs"
log="$REPORT_DIR/agent-logs/$(date +%H%M%S)-$agent-$(basename "$prompt_file" .txt).log"
cd "$RUN/megalinter-training" || { echo "no learner clone: run reset-fork.sh"; exit 1; }

case "$agent" in
  claude)  cmd=(claude -p "$prompt" --permission-mode acceptEdits --allowedTools "Bash(git:*)" "Bash(gh:*)" "Bash(npx mega-linter-runner:*)" "Bash(node scripts/training.mjs:*)") ;;
  # Headless modes refuse edits and commands unless told otherwise (codex exec: read-only sandbox,
  # gemini -p and copilot -p: no tool approval): the clone is a throwaway one
  codex)   cmd=(codex exec --sandbox danger-full-access "$prompt") ;;
  gemini)  cmd=(gemini --yolo -p "$prompt") ;;
  copilot) cmd=(copilot -p "$prompt" --allow-all-tools) ;;
  *) echo "agent $agent has no headless mode: walk it at F1/F2 and report NOT COVERED"; exit 3 ;;
esac

{ echo "# agent=$agent started=$(date -Iseconds)"; echo "# prompt:"; echo "$prompt"; echo "# output:"; } >"$log"
timeout "$E2E_AGENT_TIMEOUT" "${cmd[@]}" </dev/null >>"$log" 2>&1
status=$?
echo "# exit=$status finished=$(date -Iseconds)" >>"$log"
echo "$log"
exit "$status"
