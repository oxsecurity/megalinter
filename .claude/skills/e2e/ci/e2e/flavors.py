# A flavor on all the test fixtures of MegaLinter, against the same flavor of the reference
# version: linters that disappeared, that find nothing anymore, or that became much slower
import os
import re
import shutil

from common import FAIL, OK, WARN, failing, read_report, write_files

CONFIG = """---
JSON_REPORTER: true
SHOW_ELAPSED_TIME: true
FLAVOR_SUGGESTIONS: false
PRINT_ALL_FILES: false
# Results depending on the network
DISABLE_LINTERS: [SPELL_LYCHEE]
"""


def run(context):
    flavor = context.args["flavor"]
    sources = context.megalinter_sources(".automation/test")
    fixtures = os.path.join(sources, ".automation", "test")
    if not os.path.isdir(fixtures):
        context.record("FIXTURES", FAIL, "test fixtures not found")
        return
    results = {}
    for name, version in (
        ("candidate", context.megalinter),
        ("reference", context.reference),
    ):
        pull = context.pull(f"pull-{name}", version, flavor)
        if pull.code != 0:
            continue
        folder = context.workspace(name, {}, commit=False)
        shutil.copytree(fixtures, folder, dirs_exist_ok=True)
        write_files(folder, {".mega-linter.yml": CONFIG})
        context.git(folder, "add", ".")
        context.git(folder, "commit", "-q", "-m", "Fixtures")
        lint = context.lint(
            f"lint-{name}", folder, version=version, flavor=flavor, timeout=4500
        )
        _report, linters = read_report(folder)
        results[name] = {"linters": linters, "seconds": lint.seconds, "pull": pull.seconds}
        context.check(
            f"RUN-{name}",
            len(linters) > 0,
            f"{len(linters)} linters, problems in {len(failing(linters))}, exit code {lint.code}, {lint.excerpt(lines=1)}",
            otherwise=FAIL if name == "candidate" else WARN,
        )
        crashes = re.findall(r"Traceback \(most recent call last\)", lint.log)
        if name == "candidate":
            context.check(
                "NO-TRACEBACK", not crashes, f"{len(crashes)} in the console", WARN
            )
        # The two versions of a flavor do not fit together on a runner
        context.run(f"clean-{name}", ["docker", "system", "prune", "-af"])
    if len(results) == 2:
        compare(context, results["candidate"], results["reference"])


def compare(context, candidate, reference):
    context.metric("lint", candidate["seconds"], "s", reference["seconds"])
    context.metric("pull", candidate["pull"], "s", reference["pull"])
    new, old = candidate["linters"], reference["linters"]
    missing = sorted(set(old) - set(new))
    context.check("LINTERS-MISSING", not missing, f"removed or inactive: {missing}", WARN)

    def errors(linter):
        return linter.get("total_number_errors") or 0

    common = sorted(set(new) & set(old))
    lost = [name for name in common if errors(old[name]) and not errors(new[name])]
    context.check("FINDINGS-LOST", not lost, f"no error found anymore: {lost}", WARN)
    slower = [
        f"{name} {old[name].get('elapsed_time_s')}s -> {new[name].get('elapsed_time_s')}s"
        for name in common
        if (new[name].get("elapsed_time_s") or 0)
        > max(10, 2 * (old[name].get("elapsed_time_s") or 0))
        and (new[name].get("elapsed_time_s") or 0)
        > (old[name].get("elapsed_time_s") or 0) + 10
    ]
    context.check("LINTERS-SLOWER", not slower, slower, WARN)
    changed = [
        f"{name} {errors(old[name])} -> {errors(new[name])}"
        for name in common
        if errors(old[name]) != errors(new[name]) and name not in lost
    ]
    context.record("FINDINGS-CHANGED", OK, f"for information: {changed}")
