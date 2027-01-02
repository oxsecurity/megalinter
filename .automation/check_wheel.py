#!/usr/bin/env python3
# Checks the megalinter wheel before its publication (.github/actions/build-wheel): every packaged
# file must be identical to the one of the commit, and the wheel must contain nothing else
#
#   check_wheel.py <wheel folder>   prints a Markdown summary, exit code 1 when a check fails
import argparse
import hashlib
import logging
import re
import subprocess
import sys
import zipfile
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


def read_wheel(wheel: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(wheel) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def dist_info(wheel: Path) -> str:
    return "-".join(wheel.name.split("-")[:2]) + ".dist-info/"


def find_problems(
    files: dict[str, bytes], committed: dict[str, str], metadata_dir: str
) -> list[str]:
    problems = [f"{name} is missing" for name in REQUIRED_FILES if name not in files]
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
    for problem in problems:
        logging.error(f"::error::{wheel.name}: {problem}")
    if problems:
        return 1
    sys.stdout.write(build_summary(wheel, files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
