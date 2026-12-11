#!/usr/bin/env bash
# Paths and names of the training e2e scenario, derived from this file's location. Source it.
# MEGALINTER_HOME is left alone: it is the home folder of native mode, the agents must use the learner default
E2E_TRAINING="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEGALINTER_REPO="${MEGALINTER_REPO:-$(cd "$E2E_TRAINING/../../../../.." && pwd)}"
COURSE="${COURSE:-$(cd "$MEGALINTER_REPO/.." && pwd)/megalinter-training}"
E2E_RUN_ID="${E2E_RUN_ID:-$(date +%Y%m%d-%H%M)}"
RUN="${RUN:-${TMPDIR:-/tmp}/megalinter-training-e2e/$E2E_RUN_ID}"
REPORT_DIR="${REPORT_DIR:-$MEGALINTER_REPO/e2e-report/training/$E2E_RUN_ID}"
E2E_FORK_NAME="${E2E_FORK_NAME:-megalinter-training}"
E2E_AGENT="${E2E_AGENT:-claude}"
# Model of the learner agent (claude only): an alias (sonnet, opus) or a model id. Sonnet is the default a
# learner gets on most plans, and the walk must hold with it
E2E_AGENT_MODEL="${E2E_AGENT_MODEL:-sonnet}"
E2E_LEVELS="${E2E_LEVELS:-1}"
E2E_AGENT_TIMEOUT="${E2E_AGENT_TIMEOUT:-900}"
# The MegaLinter plugin as a learner installs it (/plugin install megalinter@megalinter = oxsecurity/megalinter main):
# a shallow clone loaded with --plugin-dir, so the walk never depends on the maintainer's installed plugins.
# Beside $RUN, not in it: the projects folder is the learner's, and VS Code shows it in Lab 1.2
E2E_PLUGIN_DIR="${E2E_PLUGIN_DIR:-$(dirname "$RUN")/plugin-megalinter}"
export E2E_TRAINING MEGALINTER_REPO COURSE E2E_RUN_ID RUN REPORT_DIR E2E_FORK_NAME E2E_AGENT E2E_AGENT_MODEL E2E_LEVELS E2E_AGENT_TIMEOUT E2E_PLUGIN_DIR
