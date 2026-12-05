#!/usr/bin/env bash
# Paths and names of the training e2e scenario, derived from this file's location. Source it.
E2E_TRAINING="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEGALINTER_HOME="${MEGALINTER_HOME:-$(cd "$E2E_TRAINING/../../../../.." && pwd)}"
COURSE="${COURSE:-$(cd "$MEGALINTER_HOME/.." && pwd)/megalinter-training}"
E2E_RUN_ID="${E2E_RUN_ID:-$(date +%Y%m%d-%H%M)}"
RUN="${RUN:-${TMPDIR:-/tmp}/megalinter-training-e2e/$E2E_RUN_ID}"
REPORT_DIR="${REPORT_DIR:-$MEGALINTER_HOME/e2e-report/training/$E2E_RUN_ID}"
E2E_FORK_NAME="${E2E_FORK_NAME:-megalinter-training}"
E2E_AGENT="${E2E_AGENT:-claude}"
E2E_LEVELS="${E2E_LEVELS:-1}"
E2E_AGENT_TIMEOUT="${E2E_AGENT_TIMEOUT:-900}"
export E2E_TRAINING MEGALINTER_HOME COURSE E2E_RUN_ID RUN REPORT_DIR E2E_FORK_NAME E2E_AGENT E2E_LEVELS E2E_AGENT_TIMEOUT
