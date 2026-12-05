#!/usr/bin/env bash
# Every prerequisite of the training e2e scenario, one line each: OK, WARN or MISSING
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
missing=0
ok() { printf 'OK       %s\n' "$1"; }
warn() { printf 'WARN     %s\n' "$1"; }
miss() { printf 'MISSING  %s\n' "$1"; missing=$((missing + 1)); }
have() { command -v "$1" >/dev/null 2>&1; }

for tool in git node npx python gh; do
  have "$tool" && ok "$tool ($("$tool" --version 2>&1 | head -1))" || miss "$tool is not installed"
done
have uv && ok "uv" || warn "uv missing: native mode setup needs it (lab 1.1 installs it for learners)"

if have gh; then
  if gh auth status >/dev/null 2>&1; then
    scopes="$(gh auth status 2>&1 | grep -i 'token scopes' | head -1)"
    ok "gh signed in ($(gh api user --jq .login 2>/dev/null))"
    for scope in repo workflow delete_repo; do
      echo "$scopes" | grep -q "$scope" && ok "gh scope $scope" || miss "gh scope $scope (gh auth refresh -s $scope)"
    done
  else
    miss "gh is not signed in (gh auth login)"
  fi
fi

[ -d "$COURSE/.git" ] && ok "course clone $COURSE" || miss "course clone: git clone https://github.com/oxsecurity/megalinter-training.git $COURSE"
[ -f "$COURSE/training-manifest.json" ] || warn "no training-manifest.json in $COURSE (course not built yet?)"

agents=0
for agent in claude codex gemini copilot; do
  if have "$agent"; then ok "agent $agent"; agents=$((agents + 1)); else warn "agent $agent not installed: its walk is NOT COVERED"; fi
done
[ "$agents" -gt 0 ] || miss "no coding agent installed"

if [ -n "${GITLAB_E2E_TOKEN:-}" ]; then ok "GITLAB_E2E_TOKEN set"; else warn "GITLAB_E2E_TOKEN not set: Level 3 GitLab labs NOT COVERED"; fi
[ -n "${E2E_GRAFANA_URL:-}" ] && ok "Grafana Cloud stack" || warn "E2E_GRAFANA_URL not set: lab 3.7 NOT COVERED"
[ -n "${E2E_GOOGLE_API_KEY:-}" ] && ok "Google AI Studio key" || warn "E2E_GOOGLE_API_KEY not set: lab 3.8 NOT COVERED"

if curl -fsS -m 3 http://127.0.0.1:9222/json/version >/dev/null 2>&1; then
  ok "Chrome with remote debugging on 9222"
else
  warn "no Chrome on 9222: captures and clicks with no API NOT COVERED (chrome --remote-debugging-port=9222, signed in to GitHub and GitLab)"
fi

[ "$missing" -eq 0 ] && echo "Ready." || { echo "$missing item(s) MISSING: ask the user for them."; exit 1; }
