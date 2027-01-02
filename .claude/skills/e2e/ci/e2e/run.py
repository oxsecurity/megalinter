# Entry point of the test repository: python e2e/run.py <scenario>, versions in the environment
import argparse
import importlib
import json
import os
import sys
import traceback

from common import FAIL, Context

SCENARIOS = {
    "install": "install",
    "features": "features",
    "configuration": "configuration",
    "edge-cases": "edge_cases",
    "options": "options",
    "security": "security",
    "native": "native_mode",
    "reporters": "reporters",
    "merge-requests": "merge_requests",
    "performance": "performance",
    "hooks": "precommit_hooks",
    "custom-flavor": "custom_flavor",
    "flavors": "flavors",
    "standalone": "standalone",
    "heavy-repository": "heavy_repository",
    "claude-plugin": "claude_plugin",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=sorted(SCENARIOS))
    parser.add_argument("--output", default="e2e-results")
    arguments = parser.parse_args()
    context = Context(
        arguments.scenario,
        os.environ.get("E2E_JOB") or arguments.scenario,
        json.loads(os.environ.get("E2E_ARGS") or "{}"),
        arguments.output,
        {
            "megalinter": os.environ["E2E_MEGALINTER"],
            "runner": os.environ["E2E_RUNNER"],
            "reference": os.environ["E2E_REFERENCE"],
        },
    )
    try:
        importlib.import_module(SCENARIOS[arguments.scenario]).run(context)
    except Exception:
        context.record("SCRIPT-ERROR", FAIL, traceback.format_exc()[-800:])
    finally:
        context.save()
        context.cleanup()
    return 1 if any(check["status"] == FAIL for check in context.checks) else 0


if __name__ == "__main__":
    sys.exit(main())
