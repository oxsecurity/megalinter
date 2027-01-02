#!/usr/bin/env bash
# shellcheck source-path=SCRIPTDIR
# Sends one prompt, verbatim, to a headless coding agent in the learner's clone
#   agent-run.sh <prompt-file> [agent]     (agent defaults to $E2E_AGENT)
# E2E_AGENT_CWD overrides the folder the agent starts in (Lab 1.2 starts in the projects folder, $RUN)
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=env.sh
source "$here/env.sh"
prompt_file="${1:?usage: agent-run.sh <prompt-file> [agent]}"
agent="${2:-$E2E_AGENT}"
prompt="$(cat "$prompt_file")"
# An answer written as a list starts with "-": claude -p would read it as an option, and send nothing
[[ "$prompt" == -* ]] && prompt=" $prompt"
mkdir -p "$REPORT_DIR/agent-logs"
base="$REPORT_DIR/agent-logs/$(date +%H%M%S)-$agent-$(basename "$prompt_file" .txt)"
log="$base.log"
cwd="${E2E_AGENT_CWD:-$RUN/megalinter-training}"
cd "$cwd" || {
  echo "no folder $cwd: run reset-fork.sh"
  exit 1
}

# What a learner approves when the agent asks: the commands the labs name (git, gh, npx, the runner) and
# what native mode runs (uv, uvx, node). Any other denial is logged and is a finding about the lab
learner_tools=("Bash(git:*)" "Bash(gh:*)" "Bash(npx:*)" "Bash(node:*)" "Bash(uv:*)" "Bash(uvx:*)"
  "Bash(mega-linter-runner:*)" "Bash(cd:*)" "Bash(ls:*)" "Bash(cat:*)" "Bash(mkdir:*)" "Skill" "Read" "Glob" "Grep"
  # Claude Code starts in Manual mode when auto is not available: the edits in the clone stay allowed
  "Edit(./**)")
# Claude Code on Windows also has a PowerShell tool, and often prefers it to Bash: same commands, its own rules
for tool in git gh npx node uv uvx mega-linter-runner cd ls cat mkdir Set-Location Get-ChildItem Get-Content; do
  learner_tools+=("PowerShell($tool:*)")
done

# A learner has no global mega-linter-runner, and the setup skill prefers the one on PATH: a maintainer's
# (often `npm link`ed to a MegaLinter checkout) would replace the published @beta runner the labs teach.
# Drop every PATH folder that holds one
learner_path=""
IFS=':' read -r -a path_dirs <<<"$PATH"
for dir in "${path_dirs[@]}"; do
  if [ -e "$dir/mega-linter-runner" ] || [ -e "$dir/mega-linter-runner.cmd" ]; then
    echo "# hidden from the agent's PATH (global mega-linter-runner): $dir" >>"$log.pathnote"
    continue
  fi
  learner_path="${learner_path:+$learner_path:}$dir"
done

# Claude Code's Bash tool rebuilds PATH from the login shell: the same filter runs before each command
CLAUDE_ENV_FILE="$(cygpath -w "$here/learner-env.sh" 2>/dev/null || echo "$here/learner-env.sh")"
export CLAUDE_ENV_FILE

# E2E_RESUME=<session id> answers a question the agent asked, in its session (the lab tells the learner
# what to answer): a learner keeps the conversation open, a fresh session would lose the question
resume=()
[ -n "${E2E_RESUME:-}" ] && resume=(--resume "$E2E_RESUME")

# The learner's Claude configuration (the one of vscode.ps1): the maintainer's memory, skills and CLAUDE.md stay
# out of the walk. Its npm configuration holds no token, and Docker never runs on this computer
if [ -n "${E2E_CLAUDE_PROFILE:-}" ]; then
  learner_config="$E2E_CLAUDE_PROFILE"
elif [ -n "${LOCALAPPDATA:-}" ]; then
  learner_config="$(cygpath -m "$LOCALAPPDATA")/megalinter-e2e-claude"
else
  learner_config="$HOME/.local/share/megalinter-e2e-claude"
fi
if [ "$agent" = "claude" ] && [ ! -d "$learner_config" ]; then
  echo "no learner Claude configuration $learner_config: ask the user to run 'claude auth login' with CLAUDE_CONFIG_DIR set to this folder"
  exit 1
fi
# The npm configuration of the maintainer without its credentials, with the filter of vscode.ps1
learner_npmrc="$(dirname "$RUN")/learner-npmrc"
mkdir -p "$(dirname "$RUN")"
grep -viE '^[[:space:]]*//|_auth|_password|username|email|token' "$HOME/.npmrc" >"$learner_npmrc" 2>/dev/null
# Every variable of the calling Claude session is removed, as vscode.ps1 does
learner_env=(-u MEGALINTER_HOME)
while IFS= read -r name; do
  case "$name" in
  CLAUDE_ENV_FILE) ;;
  CLAUDE* | ANTHROPIC_*) learner_env+=(-u "$name") ;;
  esac
done < <(compgen -e)
# No container engine answers there: the runner starts docker itself, which the deny rules below do not see
learner_env+=("CLAUDE_CONFIG_DIR=$learner_config" "NPM_CONFIG_USERCONFIG=$learner_npmrc"
  "DOCKER_HOST=tcp://127.0.0.1:1" "CONTAINER_HOST=tcp://127.0.0.1:1")
# A prompt is not a limit: these options run the commands of a repository on this computer. The agent used one of
# them by itself on 2027-01-02. The approval of Labs 2.8 and 3.9 is given by the user, never by the agent
denied=""
for tool in Bash PowerShell; do
  for rule in "docker:*" "docker-compose:*" "podman:*" "*--trust-repo-commands*" "*--approve-repo*" \
    "*--always-approve-repo*" "*NATIVE_TRUST_REPO_COMMANDS*" "*NATIVE_REPO_APPROVED*" "*approved-repositories.json*" "git *--no-verify*"; do
    denied="$denied,\"$tool($rule)\""
  done
done
learner_settings="{\"attribution\":{\"commit\":\"\",\"pr\":\"\"},\"permissions\":{\"deny\":[${denied#,}]}}"

case "$agent" in
# Learner fidelity: only the MegaLinter plugin (E2E_PLUGIN_DIR, a clone of oxsecurity/megalinter main, as
# /plugin install gives it), never the maintainer's user plugins and settings (--setting-sources)
claude) cmd=(claude -p "$prompt" ${resume[@]+"${resume[@]}"} --model "$E2E_AGENT_MODEL" --permission-mode "${E2E_PERMISSION_MODE:-auto}"
  --setting-sources "project,local" --settings "$learner_settings"
  --plugin-dir "$E2E_PLUGIN_DIR" --output-format stream-json --verbose --allowedTools "${learner_tools[@]}") ;;
# Headless modes refuse edits and commands unless told otherwise (codex exec: read-only sandbox,
# gemini -p and copilot -p: no tool approval): the clone is a throwaway one
codex) cmd=(codex exec --sandbox danger-full-access "$prompt") ;;
gemini) cmd=(gemini --yolo -p "$prompt") ;;
copilot) cmd=(copilot -p "$prompt" --allow-all-tools) ;;
*)
  echo "agent $agent has no headless mode: walk it at F1/F2 and report NOT COVERED"
  exit 3
  ;;
esac

{
  echo "# agent=$agent model=${E2E_AGENT_MODEL} cwd=$cwd started=$(date -Iseconds)"
  echo "# prompt:"
  echo "$prompt"
  echo "# output:"
} >"$log"
# MEGALINTER_HOME is native mode's home folder: a maintainer's value must never leak into the learner's agent
if [ "$agent" = "claude" ]; then
  timeout "$E2E_AGENT_TIMEOUT" env "${learner_env[@]}" PATH="$learner_path" "${cmd[@]}" </dev/null >"$base.jsonl" 2>>"$log"
  status=$?
  node "$here/transcript.mjs" "$base.jsonl" >>"$log"
else
  timeout "$E2E_AGENT_TIMEOUT" env "${learner_env[@]}" PATH="$learner_path" "${cmd[@]}" </dev/null >>"$log" 2>&1
  status=$?
fi
echo "# exit=$status finished=$(date -Iseconds)" >>"$log"
echo "$log"
exit "$status"
