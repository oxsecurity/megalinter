#!/usr/bin/env python
"""Add the Markdown pages to a version of the documentation site, for coding agents.

mike publishes only the HTML pages. This script adds a commit to the local gh-pages branch, after
"mike deploy <version>" and before the push:

- docs/**/*.md next to the HTML pages, and llms.txt with links to this version
- llms.txt at the root of the site. It describes the latest release, or this version as long as
  no release has published its Markdown pages

Usage: python .automation/publish_docs_markdown.py <version>
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from generate_llms_txt import DOC_URL, DOCS_DIR, OUTPUT_PATH

BRANCH = "refs/heads/gh-pages"
RELEASE_VERSION = "latest"


def is_root_version(version: str) -> bool:
    if version == RELEASE_VERSION:
        return True
    release_llms_txt = f"{BRANCH}:{RELEASE_VERSION}/llms.txt"
    result = subprocess.run(
        ["git", "cat-file", "-e", release_llms_txt], capture_output=True, check=False
    )
    return result.returncode != 0


def list_files(version: str) -> dict[str, bytes]:
    docs_dir = Path(DOCS_DIR)
    files = {
        f"{version}/{path.relative_to(docs_dir).as_posix()}": path.read_bytes()
        for path in sorted(docs_dir.rglob("*.md"))
    }
    version_url = DOC_URL.replace(f"/{RELEASE_VERSION}/", f"/{version}/")
    llms_txt = (
        Path(OUTPUT_PATH).read_bytes().replace(DOC_URL.encode(), version_url.encode())
    )
    files[f"{version}/llms.txt"] = llms_txt
    if is_root_version(version):
        files["llms.txt"] = llms_txt
    return files


def build_fast_import_stream(files: dict[str, bytes], message: str) -> bytes:
    committer = subprocess.run(
        ["git", "var", "GIT_COMMITTER_IDENT"], check=True, capture_output=True
    ).stdout.strip()
    content = message.encode()
    parts = [
        f"commit {BRANCH}\n".encode(),
        b"committer " + committer + b"\n",
        f"data {len(content)}\n".encode() + content + b"\n",
        f"from {BRANCH}^0\n".encode(),
    ]
    for path, data in files.items():
        parts.append(f"M 100644 inline {path}\ndata {len(data)}\n".encode())
        parts.append(data + b"\n")
    return b"".join(parts)


def publish(version: str) -> None:
    files = list_files(version)
    # Writes in the branch without checking out the many versions of the site
    subprocess.run(
        ["git", "fast-import", "--quiet"],
        input=build_fast_import_stream(files, f"Add the Markdown pages of {version}"),
        check=True,
    )
    logging.info(f"Added {len(files)} files to {BRANCH} for {version}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(sys.argv) != 2:
        sys.exit("Usage: python .automation/publish_docs_markdown.py <version>")
    publish(sys.argv[1])
