#!/usr/bin/env bash
# Puts the throwaway fork and the learner's clone back to what a brand new fork gives a learner
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
login="$(gh api user --jq .login | tr -d '\r')"
fork="$login/$E2E_FORK_NAME"

if [ "${1:-}" != "--yes" ]; then
  echo "This deletes $fork on GitHub (if it exists) and $RUN. Re-run with --yes to proceed."
  exit 2
fi
if gh repo view "$fork" >/dev/null 2>&1; then
  is_fork="$(gh repo view "$fork" --json isFork --jq .isFork | tr -d '\r')"
  [ "$is_fork" = "true" ] || { echo "Refusing: $fork exists and is not a fork"; exit 1; }
fi
# GitHub allows one fork per account, and gh reuses (and renames) an existing one: only a fork this
# script created, marked by its description, is ever deleted, never the account's real working fork
marker="megalinter-training e2e throwaway fork"
existing="$(gh repo list "$login" --fork --limit 1000 --json name,parent,description \
  --jq '.[] | select(.parent.owner.login=="oxsecurity" and .parent.name=="megalinter-training") | "\(.name)\t\(.description)"' | tr -d '\r')"
if [ -n "$existing" ]; then
  name="${existing%%$'\t'*}"
  description="${existing#*$'\t'}"
  if [ "$description" != "$marker" ]; then
    echo "Refusing: $login/$name is a fork of the course that this script did not create (GitHub allows one fork per account)."
    echo "Delete it by hand if it is disposable, or run the e2e with another GitHub account."
    exit 1
  fi
  gh repo delete "$login/$name" --yes
  sleep 5
fi
gh repo fork oxsecurity/megalinter-training --clone=false --fork-name "$E2E_FORK_NAME"
for _ in 1 2 3 4 5 6; do gh repo view "$fork" >/dev/null 2>&1 && break; sleep 5; done
gh repo edit "$fork" --description "$marker"
rm -rf "$RUN"
mkdir -p "$RUN" "$REPORT_DIR"
git clone "https://github.com/$fork.git" "$RUN/megalinter-training"
git -C "$RUN/megalinter-training" remote add upstream https://github.com/oxsecurity/megalinter-training.git
echo "Fork $fork cloned in $RUN/megalinter-training. Actions are off until the banner is clicked (lab 1.2)."
