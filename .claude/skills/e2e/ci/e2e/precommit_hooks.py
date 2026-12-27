# The hooks of .pre-commit-hooks.yaml with the pre-commit framework, from the tested version
import os
import sys

from common import SKIP, read_file
from demo import DEMO_FILES, FILE_LINTERS, FIXED_PYTHON, config, yaml_list

# renovate: datasource=pypi depName=pre-commit
PRE_COMMIT_VERSION = "4.7.0"
DOCKER_HOOKS = ("megalinter-incremental", "megalinter-full")
NATIVE_HOOKS = ("megalinter-native-incremental", "megalinter-native-full")


def run(context):
    extra = f"MEGALINTER_VERSION: {context.megalinter}\nMEGALINTER_FLAVOR: python\n"
    extra += yaml_list("NATIVE_LINTERS", FILE_LINTERS)
    hooks = DOCKER_HOOKS + NATIVE_HOOKS
    if context.megalinter != "beta":
        # One unknown hook in the configuration makes pre-commit refuse all of them
        sources = context.megalinter_sources("megalinter/descriptors")
        published = read_file(sources, ".pre-commit-hooks.yaml")
        if published and NATIVE_HOOKS[0] not in published:
            hooks = DOCKER_HOOKS
            context.record("NATIVE-HOOKS", SKIP, "this version has no native hooks")
    precommit_config = (
        "repos:\n  - repo: https://github.com/oxsecurity/megalinter\n"
        f"    rev: {context.source_ref}\n    hooks:\n"
    ) + "".join(f"      - id: {hook}\n" for hook in hooks)
    env = {"MEGALINTER_HOME": os.path.join(context.work_dir, "home")}
    release = context.megalinter.removeprefix("v")
    for hook in hooks:
        if hook in DOCKER_HOOKS and sys.platform != "linux":
            context.record(f"HOOK-{hook}", SKIP, "the runners have no Docker")
            continue
        files = dict(DEMO_FILES, **{".pre-commit-config.yaml": precommit_config})
        folder = context.workspace(hook, files, config(extra))
        # As documented: a hook can not ask to install a missing runtime
        if hook == NATIVE_HOOKS[0]:
            context.run_runner(
                "install-linters",
                folder,
                "--install-linters",
                "--release",
                release,
                env=env,
            )
        command = [
            "uvx",
            f"pre-commit=={PRE_COMMIT_VERSION}",
            "run",
            hook,
            "--verbose",
            "--files",
        ]
        result = context.run(
            hook, command + ["src/app.py", "src/totals.py"], cwd=folder, env=env
        )
        context.own(folder)
        context.check(
            f"HOOK-{hook}",
            result.code != 0
            and read_file(folder, "src/app.py") == FIXED_PYTHON
            and "missing_name"
            in result.log + read_file(folder, "megalinter-reports/megalinter.log"),
            f"exit code {result.code}, {result.excerpt(lines=3)}",
        )
        context.metric(f"hook-{hook}", result.seconds, "s")
