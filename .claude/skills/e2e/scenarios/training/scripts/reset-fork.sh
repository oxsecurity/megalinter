#!/usr/bin/env bash
# shellcheck source-path=SCRIPTDIR
# Puts the throwaway fork and the learner's clone back to what a brand new fork gives a learner
set -euo pipefail
# shellcheck source=env.sh
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
login="$(gh api user --jq .login | tr -d '\r')"
fork="$login/$E2E_FORK_NAME"

if [ "${1:-}" != "--yes" ]; then
  echo "This deletes $fork on GitHub (if it exists), the Level 3 repositories marked as throwaways, and $RUN. Re-run with --yes to proceed."
  exit 2
fi
if gh repo view "$fork" >/dev/null 2>&1; then
  is_fork="$(gh repo view "$fork" --json isFork --jq .isFork | tr -d '\r')"
  [ "$is_fork" = "true" ] || {
    echo "Refusing: $fork exists and is not a fork"
    exit 1
  }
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
# The Level 3 repositories of an earlier walk (config, cli, flavor, legacy) live next to the fork, under
# the same account: a name already taken makes the lab's gh repo create fail. Only a repository marked
# as a throwaway by the walk (runbook, Level 3) is deleted, never one this account uses for real
repo_marker="megalinter-training e2e throwaway repository"
level3_repos="$(node -e 'const u=require(process.argv[1]);console.log(u.repos.filter((r)=>r.level===3).map((r)=>r.name).join(" "))' "$COURSE/training-universe.json")"
for name in $level3_repos; do
  gh repo view "$login/$name" >/dev/null 2>&1 || continue
  # A renamed repository still answers on its old name (redirect): the name is free, keep it
  [ "$(gh repo view "$login/$name" --json name --jq .name | tr -d '\r')" = "$name" ] || continue
  description="$(gh repo view "$login/$name" --json description --jq .description | tr -d '\r')"
  if [ "$description" = "$repo_marker" ]; then
    gh repo delete "$login/$name" --yes
  else
    echo "Kept $login/$name: it is not marked as a throwaway. Delete it by hand before walking Level 3, or use another account."
  fi
done
# The fork page copies the main branch only by default; gh copies every branch unless told
gh repo fork oxsecurity/megalinter-training --clone=false --fork-name "$E2E_FORK_NAME" --default-branch-only
for _ in 1 2 3 4 5 6; do
  gh repo view "$fork" >/dev/null 2>&1 && break
  sleep 5
done
gh repo edit "$fork" --description "$marker"
rm -rf "$RUN"
mkdir -p "$RUN" "$REPORT_DIR"
# Lab 1.2 asks the agent to clone the fork itself, from the projects folder ($RUN): clone here only when
# the walk starts after Lab 1.2 (--clone)
if [ "${2:-}" = "--clone" ]; then
  git clone "https://github.com/$fork.git" "$RUN/megalinter-training"
  echo "Fork $fork cloned in $RUN/megalinter-training."
fi
# The plugin as a learner installs it (agent-run.sh loads it with --plugin-dir)
rm -rf "$E2E_PLUGIN_DIR"
git clone -q --depth 1 https://github.com/oxsecurity/megalinter.git "$E2E_PLUGIN_DIR"
echo "Fork $fork ready. Actions are off until the banner is clicked (lab 1.2)."
