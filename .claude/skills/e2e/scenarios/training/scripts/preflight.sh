#!/usr/bin/env bash
# shellcheck source-path=SCRIPTDIR
# Every prerequisite of the training e2e scenario, one line each: OK, WARN or MISSING
# shellcheck source=env.sh
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
missing=0
ok() { printf 'OK       %s\n' "$1"; }
warn() { printf 'WARN     %s\n' "$1"; }
miss() {
  printf 'MISSING  %s\n' "$1"
  missing=$((missing + 1))
}
have() { command -v "$1" >/dev/null 2>&1; }

for tool in git node npx python gh; do
  if have "$tool"; then ok "$tool ($("$tool" --version 2>&1 | head -1))"; else miss "$tool is not installed"; fi
done
if have uv; then ok "uv"; else warn "uv missing: native mode setup needs it (lab 1.1 installs it for learners)"; fi

if have gh; then
  if gh auth status >/dev/null 2>&1; then
    scopes="$(gh auth status 2>&1 | grep -i 'token scopes' | head -1)"
    ok "gh signed in ($(gh api user --jq .login 2>/dev/null))"
    for scope in repo workflow delete_repo; do
      if echo "$scopes" | grep -q "$scope"; then ok "gh scope $scope"; else miss "gh scope $scope (gh auth refresh -s $scope)"; fi
    done
  else
    miss "gh is not signed in (gh auth login)"
  fi
fi

if [ -e "$COURSE/.git" ]; then ok "course clone $COURSE"; else miss "course clone: git clone https://github.com/oxsecurity/megalinter-training.git $COURSE"; fi
[ -f "$COURSE/training-manifest.json" ] || warn "no training-manifest.json in $COURSE (course not built yet?)"

agents=0
for agent in claude codex gemini copilot; do
  if have "$agent"; then
    ok "agent $agent"
    agents=$((agents + 1))
  else warn "agent $agent not installed: its walk is NOT COVERED"; fi
done
[ "$agents" -gt 0 ] || miss "no coding agent installed"

if [ -n "${E2E_GRAFANA_URL:-}" ]; then ok "Grafana Cloud stack"; else warn "E2E_GRAFANA_URL not set: lab 3.7 NOT COVERED"; fi
if [ -n "${E2E_GOOGLE_API_KEY:-}" ]; then ok "Google AI Studio key"; else warn "E2E_GOOGLE_API_KEY not set: lab 3.8 NOT COVERED"; fi

if curl -fsS -m 3 http://127.0.0.1:9222/json/version >/dev/null 2>&1; then
  ok "Chrome with remote debugging on 9222"
else
  warn "no Chrome on 9222: captures and clicks with no API NOT COVERED (chrome --remote-debugging-port=9222, signed in to GitHub)"
fi

# Claude Code reads the CLAUDE.md files of every folder above the learner clone, ~/.claude/CLAUDE.md included
# (as project instructions): under $HOME, the learner agent follows the maintainer's own instructions
if [ -f "$HOME/.claude/CLAUDE.md" ] || [ -f "$HOME/CLAUDE.md" ]; then
  warn "$HOME holds a CLAUDE.md: clone the learner fork outside $HOME (for example C:/megalinter-e2e/projects), or the learner agent follows it"
fi

# The course's agent screenshots: VS Code with the Claude Code extension, driven by scripts/vscode/ (Windows)
case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*)
  local_app="$(cygpath -u "${LOCALAPPDATA:-$HOME/AppData/Local}")"
  if [ -f "$local_app/Programs/Microsoft VS Code/Code.exe" ] || have code; then ok "VS Code"; else miss "VS Code is not installed: the agent screenshots need it"; fi
  extensions="$local_app/megalinter-e2e-vscode-ext"
  for ext in anthropic.claude-code redhat.vscode-yaml; do
    if compgen -G "$extensions/$ext-*" >/dev/null || compgen -G "$HOME/.vscode/extensions/$ext-*" >/dev/null; then
      ok "VS Code extension $ext"
    else
      miss "VS Code extension $ext: install it in VS Code (vscode.ps1 copies it into the learner profile)"
    fi
  done
  learner="$local_app/megalinter-e2e-claude"
  # Only whether the credentials file exists: it is never read
  if [ -f "$learner/.credentials.json" ]; then ok "learner Claude configuration signed in"; else miss "learner Claude configuration not signed in: ask the user to run 'powershell -File scripts/vscode/vscode.ps1 signin' once"; fi
  if grep -qs 'megalinter@megalinter' "$learner/plugins/installed_plugins.json"; then ok "MegaLinter plugin in the learner configuration"; else warn "MegaLinter plugin not installed in the learner configuration: vscode.ps1 signin installs it"; fi
  if [ -d "$local_app/megalinter-e2e-tools/node_modules/playwright-core" ]; then ok "playwright-core for drive.mjs"; else warn "playwright-core missing: npm install --prefix \"$local_app/megalinter-e2e-tools\" playwright-core"; fi
  if curl -fsS -m 3 "http://127.0.0.1:${E2E_VSCODE_PORT:-9224}/json/version" >/dev/null 2>&1; then
    warn "port ${E2E_VSCODE_PORT:-9224} answers: an e2e VS Code is running (vscode.ps1 start restarts it), or another program uses it (-Port)"
  else
    ok "port ${E2E_VSCODE_PORT:-9224} free for the e2e VS Code"
  fi
  ;;
*) warn "not Windows: the VS Code screenshots (scripts/vscode/) are NOT COVERED, headless agent-run.sh walks only" ;;
esac

if [ "$missing" -gt 0 ]; then
  echo "$missing item(s) MISSING: ask the user for them."
  exit 1
fi
echo "Ready."
