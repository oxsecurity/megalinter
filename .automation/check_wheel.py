#!/usr/bin/env python3
# Checks the megalinter wheel before its publication (.github/actions/build-wheel): every packaged
# file must be identical to the one of the commit, and the wheel must contain nothing else. What the
# build writes (core requirements, commands, dependencies) must match uv.lock and pyproject.toml
#
#   check_wheel.py <wheel folder>   prints a Markdown summary, exit code 1 when a check fails
import argparse
import hashlib
import logging
import re
import subprocess
import sys
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

PACKAGE = "megalinter/"
TESTS = "megalinter/tests/"
NATIVE_LOCKS = "megalinter/descriptors/native-locks/"
CORE_LOCK = "megalinter/_core-requirements.lock"
VERSION_FILE = "megalinter/__about__.py"
VERSION_FILE_RE = re.compile(rb'__version__ = "[0-9A-Za-z.+-]+"\n')
# Copied from TEMPLATES by the publishing steps
PACKAGED_TEMPLATES = "megalinter/_templates/"
TEMPLATES = "TEMPLATES/"
# Written at build time: their content is not in the commit
GENERATED_FILES = (CORE_LOCK, VERSION_FILE)
REQUIRED_FILES = (
    "megalinter/cli.py",
    CORE_LOCK,
    f"{PACKAGED_TEMPLATES}mega-linter.yml",
    "megalinter/descriptors/native-runtimes.yml",
)
CORE_REQUIREMENT_RE = re.compile(
    r"(?P<name>[\w.-]+)==(?P<version>[^\s;]+)(?: ?;(?:(?!--)[^#])*?)?"
    r"(?P<hashes>(?:\s+--hash=sha256:[0-9a-f]{64})+)\s*"
)
METADATA_FILES = ("METADATA", "WHEEL", "entry_points.txt", "RECORD", "licenses/LICENSE")


def git_blob_id(content: bytes) -> str:
    # Git object id, not a security check by itself
    return hashlib.sha1(
        b"blob %d\0" % len(content) + content, usedforsecurity=False
    ).hexdigest()


def read_committed_files() -> dict[str, str]:
    output = subprocess.run(
        ["git", "ls-tree", "-r", "-z", "HEAD", PACKAGE, TEMPLATES],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    committed = {}
    for entry in filter(None, output.split("\0")):
        metadata, path = entry.split("\t", 1)
        committed[path] = metadata.split(" ")[2]
    return committed


def read_committed_toml(path: str) -> dict:
    content = subprocess.run(
        ["git", "show", f"HEAD:{path}"], check=True, capture_output=True
    ).stdout
    return tomllib.loads(content.decode("utf-8"))


def read_wheel(wheel: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(wheel) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def dist_info(wheel: Path) -> str:
    return "-".join(wheel.name.split("-")[:2]) + ".dist-info/"


def find_problems(
    files: dict[str, bytes], committed: dict[str, str], metadata_dir: str
) -> list[str]:
    expected = {
        (
            path.replace(TEMPLATES, PACKAGED_TEMPLATES, 1)
            if path.startswith(TEMPLATES)
            else path
        )
        for path in committed
        if not path.startswith(TESTS)
    }
    problems = [
        f"{name} is missing"
        for name in sorted(expected.union(REQUIRED_FILES).difference(files))
    ]
    if not any(name.startswith(NATIVE_LOCKS) for name in files):
        problems.append("the native locks are missing")
    metadata_files = {metadata_dir + name for name in METADATA_FILES}
    for name, content in files.items():
        if name in metadata_files or name == CORE_LOCK:
            continue
        if name.startswith(TESTS):
            problems.append(f"{name} is a test, and must not be packaged")
        elif name == VERSION_FILE:
            if not VERSION_FILE_RE.fullmatch(content):
                problems.append(f"{name} contains something else than the version")
        else:
            source = name.replace(PACKAGED_TEMPLATES, TEMPLATES, 1)
            if source not in committed:
                problems.append(f"{name} is not in the commit")
            elif committed[source] != git_blob_id(content):
                problems.append(f"{name} is different from the commit")
    return problems


# mega-linter-runner installs the packages of this file: each version and hash must come from uv.lock
def find_core_lock_problems(content: bytes, uv_lock: dict) -> list[str]:
    locked = {
        (package["name"], package["version"]): {
            file["hash"]
            for file in [*package.get("wheels", []), package.get("sdist", {})]
            if "hash" in file
        }
        for package in uv_lock["package"]
        if "version" in package
    }
    # Comments first: a backslash at their end does not continue them
    lines = [
        line
        for line in content.decode("utf-8").split("\n")
        if not line.lstrip().startswith("#")
    ]
    problems = []
    names = set()
    for line in "\n".join(lines).replace("\\\n", " ").split("\n"):
        if not line.strip():
            continue
        requirement = CORE_REQUIREMENT_RE.fullmatch(line)
        if requirement is None:
            problems.append(f"{CORE_LOCK} contains an unexpected line: {line.strip()}")
            continue
        name, version = requirement["name"], requirement["version"]
        names.add(name)
        hashes = set(re.findall(r"sha256:[0-9a-f]{64}", requirement["hashes"]))
        if not hashes <= locked.get((name, version), set()):
            problems.append(f"{name}=={version} of {CORE_LOCK} is not in uv.lock")
    problems += [
        f"{dependency['name']} is missing from {CORE_LOCK}"
        for package in uv_lock["package"]
        if package["source"] == {"editable": "."}
        for dependency in package["dependencies"]
        if dependency["name"] not in names
    ]
    return problems


def find_metadata_problems(
    files: dict[str, bytes], metadata_dir: str, project: dict
) -> list[str]:
    problems = []
    commands = ["[console_scripts]"] + [
        f"{name} = {target}" for name, target in project["scripts"].items()
    ]
    entry_points = files.get(f"{metadata_dir}entry_points.txt", b"").decode("utf-8")
    if sorted(filter(None, entry_points.splitlines())) != sorted(commands):
        problems.append("the commands are different from pyproject.toml")
    dependencies = project["dependencies"] + [
        f"{dependency}; extra == '{extra}'"
        for extra, extra_dependencies in project.get(
            "optional-dependencies", {}
        ).items()
        for dependency in extra_dependencies
    ]
    metadata = BytesParser().parsebytes(files.get(f"{metadata_dir}METADATA", b""))
    different = set(metadata.get_all("Requires-Dist", [])) ^ set(dependencies)
    if different:
        problems.append(
            f"dependencies different from pyproject.toml: {', '.join(sorted(different))}"
        )
    return problems


def build_summary(wheel: Path, files: dict[str, bytes]) -> str:
    written = [
        name
        for name in files
        if name in GENERATED_FILES or not name.startswith(PACKAGE)
    ]
    lines = [
        f"### {wheel.name}",
        "",
        f"- sha256: `{hashlib.sha256(wheel.read_bytes()).hexdigest()}`",
        f"- {len(files) - len(written)} files identical to the commit",
        f"- {len(written)} files written by the build:",
        "",
        "| File | sha256 |",
        "|------|--------|",
    ]
    lines += [
        f"| `{name}` | `{hashlib.sha256(files[name]).hexdigest()}` |"
        for name in sorted(written)
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    wheels = list(parser.parse_args().folder.iterdir())
    # Everything in this folder is published
    if len(wheels) != 1 or wheels[0].suffix != ".whl":
        logging.error(f"::error::Exactly one wheel expected, found {wheels}")
        return 1
    wheel = wheels[0]
    files = read_wheel(wheel)
    problems = find_problems(files, read_committed_files(), dist_info(wheel))
    problems += find_core_lock_problems(
        files.get(CORE_LOCK, b""), read_committed_toml("uv.lock")
    )
    problems += find_metadata_problems(
        files, dist_info(wheel), read_committed_toml("pyproject.toml")["project"]
    )
    for problem in problems:
        logging.error(f"::error::{wheel.name}: {problem}")
    if problems:
        return 1
    sys.stdout.write(build_summary(wheel, files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
