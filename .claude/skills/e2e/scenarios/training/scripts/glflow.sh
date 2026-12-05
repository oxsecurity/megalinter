#!/usr/bin/env bash
# Waits for the pipeline of a GitLab.com merge request, and merges it when green
#   glflow.sh <group/project> <mr-iid> [--no-merge]       needs GITLAB_E2E_TOKEN (api scope)
set -uo pipefail
project="${1:?usage: glflow.sh <group/project> <mr-iid> [--no-merge]}"
mr="${2:?mr iid}"
merge=1
[ "${3:-}" = "--no-merge" ] && merge=0
: "${GITLAB_E2E_TOKEN:?GITLAB_E2E_TOKEN is not set}"
enc="$(node -e 'console.log(encodeURIComponent(process.argv[1]))' "$project")"
api() { curl -fsS -H "PRIVATE-TOKEN: $GITLAB_E2E_TOKEN" "https://gitlab.com/api/v4/projects/$enc/$1"; }

for _ in $(seq 1 90); do
  state="$(api "merge_requests/$mr" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const m=JSON.parse(s);console.log((m.head_pipeline&&m.head_pipeline.status)||"none")})')"
  echo "pipeline: $state"
  case "$state" in
  success) break ;;
  failed | canceled | skipped)
    echo "[FAIL] pipeline of $project!$mr is $state"
    exit 1
    ;;
  esac
  sleep 20
done
[ "$state" = "success" ] || {
  echo "[FAIL] pipeline of $project!$mr still $state after 30 minutes"
  exit 1
}
echo "[OK] pipeline of $project!$mr is green"
if [ "$merge" -eq 1 ]; then
  curl -fsS -X PUT -H "PRIVATE-TOKEN: $GITLAB_E2E_TOKEN" "https://gitlab.com/api/v4/projects/$enc/merge_requests/$mr/merge" >/dev/null && echo "[OK] merged $project!$mr"
fi
