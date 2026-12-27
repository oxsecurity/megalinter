#!/usr/bin/env bash
# shellcheck source-path=SCRIPTDIR
# Puts the throwaway fork and the learner's clone back to what a brand new fork gives a learner
#   reset-fork.sh --yes [--clone]   sets the repositories of the last walk aside, then forks again
#   reset-fork.sh --close           only sets them aside, at the end of a walk
# Nothing is ever deleted on GitHub: the repositories are renamed, then archived.
# Exit code 3: the user has one click to do (Leave fork network), then run the same command again
set -euo pipefail
# shellcheck source=env.sh
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
login="$(gh api user --jq .login | tr -d '\r')"
fork="$login/$E2E_FORK_NAME"
mode="${1:-}"

if [ "$mode" != "--yes" ] && [ "$mode" != "--close" ]; then
  echo "This renames and archives $fork (if it exists) and the Level 3 repositories marked as throwaways."
  echo "With --yes, it also removes the local folder $RUN and forks the course again. With --close, it stops there."
  exit 2
fi

# Only what a walk created, marked by its description, is ever touched, never a repository this account
# uses for real
marker="megalinter-training e2e throwaway fork"
repo_marker="megalinter-training e2e throwaway repository"
suffix="-old-$(date +%Y%m%d-%H%M)"
old_fork_regex="^${E2E_FORK_NAME//./\\.}-old-[0-9]{8}-[0-9]{4}$"

# The names come from the list of the repositories: a renamed repository still answers on its old name
# (redirect) when it is asked by name. One line each: name, parent, archived, description
list_repos() {
  gh repo list "$login" --limit 1000 --json name,isArchived,parent,description \
    --jq '.[] | [.name, (if .parent then "\(.parent.owner.login)/\(.parent.name)" else "-" end), .isArchived, .description] | join("|")' | tr -d '\r'
}

# An archived repository is read-only: its secrets are removed first
set_aside() {
  local name="$1" secret
  for secret in $(gh secret list -R "$login/$name" --json name --jq '.[].name' | tr -d '\r'); do
    gh secret delete "$secret" -R "$login/$name"
  done
  gh repo rename "$name$suffix" -R "$login/$name" --yes
}

repos="$(list_repos)"
is_free() { ! grep -q "^$1|" <<<"$repos"; }

# The Level 3 repositories of an earlier walk (config, cli, flavor, legacy) live next to the fork, under
# the same account: a name already taken makes the lab's gh repo create fail
level3_repos="$(node -e 'const u=require(process.argv[1]);console.log(u.repos.filter((r)=>r.level===3).map((r)=>r.name).join(" "))' "$COURSE/training-universe.json")"
for name in $level3_repos; do
  is_free "$name" && continue
  description="$(grep "^$name|" <<<"$repos" | cut -d'|' -f4-)"
  if [ "$description" = "$repo_marker" ]; then
    set_aside "$name"
    gh repo archive "$login/$name$suffix" --yes
  else
    echo "Kept $login/$name: it is not marked as a throwaway. Rename it by hand before walking Level 3, or use another account."
  fi
done

# GitHub allows one fork per account, renamed and archived ones included: the last one must leave the
# fork network before the next one is created. This has no API, and an archived repository can not do it
existing="$(grep '^[^|]*|oxsecurity/megalinter-training|' <<<"$repos" | head -1 || true)"
if [ -n "$existing" ]; then
  name="${existing%%|*}"
  if [ "$name" = "$E2E_FORK_NAME" ] && [ "$(cut -d'|' -f4- <<<"$existing")" = "$marker" ]; then
    set_aside "$name"
    name="$name$suffix"
  elif ! [[ "$name" =~ $old_fork_regex ]]; then
    echo "Refusing: $login/$name is a fork of the course that this script did not create (GitHub allows one fork per account)."
    echo "Run the e2e with another GitHub account."
    exit 1
  fi
  echo "ASK THE USER: open https://github.com/$login/$name/settings, then Danger Zone, Leave fork network."
  echo "It is permanent, and removes the pull requests of this old fork. Then run the same command again."
  exit 3
fi
while IFS='|' read -r name parent archived _; do
  if [[ "$name" =~ $old_fork_regex ]] && [ "$parent" = "-" ] && [ "$archived" = "false" ]; then
    gh repo archive "$login/$name" --yes
  fi
done <<<"$repos"
if [ "$mode" = "--close" ]; then
  echo "The repositories of the walk are renamed and archived."
  exit 0
fi

is_free "$E2E_FORK_NAME" || {
  echo "Refusing: $fork exists and is not a fork"
  exit 1
}
# The fork page copies the main branch only by default; gh copies every branch unless told
gh repo fork oxsecurity/megalinter-training --clone=false --fork-name "$E2E_FORK_NAME" --default-branch-only
created=""
for _ in 1 2 3 4 5 6; do
  # The old name redirects to the archived fork until the new one is there
  created="$(gh repo view "$fork" --json name,isFork --jq 'select(.isFork) | .name' 2>/dev/null | tr -d '\r' || true)"
  [ "$created" = "$E2E_FORK_NAME" ] && break
  sleep 5
done
[ "$created" = "$E2E_FORK_NAME" ] || {
  echo "The new fork $fork is not there yet: check it on GitHub, then set its description to: $marker"
  exit 1
}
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
