#!/usr/bin/env bash
# Waits for the checks of a GitHub Pull Request, merges it when green, shows the failing jobs when red
#   prflow.sh <owner/repo> <pr-number> [--no-merge]
set -uo pipefail
repo="${1:?usage: prflow.sh <owner/repo> <pr-number> [--no-merge]}"
pr="${2:?pr number}"
merge=1; [ "${3:-}" = "--no-merge" ] && merge=0

echo "Waiting for the checks of $repo#$pr"
sleep 20
if ! gh pr checks "$pr" -R "$repo" --watch --interval 20 >/tmp/prflow-$$.log 2>&1; then
  cat /tmp/prflow-$$.log
  echo "[FAIL] checks of $repo#$pr are not green"
  # Only the runs of this Pull Request: the fork also holds the failed runs of earlier labs
  head="$(gh pr view "$pr" -R "$repo" --json headRefName --jq .headRefName | tr -d '\r')"
  for run in $(gh run list -R "$repo" --branch "$head" --json databaseId,conclusion --jq ".[] | select(.conclusion==\"failure\") | .databaseId" | tr -d '\r' | head -3); do
    gh run view "$run" -R "$repo" --log-failed 2>&1 | tail -40
  done
  exit 1
fi
cat /tmp/prflow-$$.log
echo "[OK] checks of $repo#$pr are green"
if [ "$merge" -eq 1 ]; then
  gh pr merge "$pr" -R "$repo" --squash --delete-branch && echo "[OK] merged $repo#$pr"
fi
