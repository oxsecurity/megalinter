# Duration of the same runs with the tested version and the reference one, alternated on the
# same machine: the load of the runner changes both
import statistics

from common import SKIP, read_report
from demo import DEMO_FILES, LINTERS, config

RUNS = 5


def run(context):
    versions = {"candidate": context.megalinter, "reference": context.reference}
    pulls = {}
    for name, version in versions.items():
        pull = context.pull(f"pull-{name}", version)
        if pull.code != 0:
            return
        pulls[name] = pull.seconds
    # The pulls are not compared: the second one reuses the layers of the first one
    context.metric("docker-pull", pulls["candidate"], "s")
    seconds = {"candidate": [], "reference": []}
    for index in range(RUNS + 1):
        for name, version in versions.items():
            folder = context.workspace(f"{name}-{index}", DEMO_FILES, config())
            result = context.lint(f"{name}-{index}", folder, version=version)
            _report, linters = read_report(folder)
            if len(linters) != len(LINTERS):
                context.check(
                    f"RUN-{name}-{index}", False, f"active linters: {sorted(linters)}"
                )
                return
            # The first run loads the image from the disk
            if index > 0:
                seconds[name].append(result.seconds)
    context.metric(
        "docker-run",
        statistics.median(seconds["candidate"]),
        "s",
        statistics.median(seconds["reference"]),
    )
    context.check("DOCKER-RUNS", True, f"{RUNS} runs of each version: {seconds}")
    context.record(
        "NATIVE-REFERENCE",
        SKIP,
        "native mode has no stable release yet: compared with the previous e2e runs",
    )
