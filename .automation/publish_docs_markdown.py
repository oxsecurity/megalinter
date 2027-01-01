#!/usr/bin/env python
"""Add the Markdown pages to a version of the documentation site, for coding agents.

mike publishes only the HTML pages. This script adds a commit to the local gh-pages branch, after
"mike deploy <version>" and before the push:

- docs/**/*.md next to the HTML pages
- llms.txt at the root of the site, for beta only, as it links to the beta pages

Usage: python .automation/publish_docs_markdown.py <version>
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from pathlib import Path

from generate_llms_txt import DOCS_DIR, OUTPUT_PATH

BRANCH = "refs/heads/gh-pages"
# llms.txt links to the pages of this version
ROOT_VERSION = "beta"
# --8<-- "../LICENSE": file included by the build of the site (pymdownx.snippets)
SNIPPET_REGEX = re.compile(r'^([ \t]*)-+8<-+ "([^"]+)"[ \t]*$', re.MULTILINE)


def read_page(path: Path) -> bytes:
    def include(match: re.Match) -> str:
        indent, target = match.groups()
        content = (Path(DOCS_DIR) / target).read_text(encoding="utf-8").rstrip("\n")
        return "\n".join(indent + line if line else "" for line in content.split("\n"))

    return SNIPPET_REGEX.sub(include, path.read_text(encoding="utf-8")).encode()


def list_files(version: str) -> dict[str, bytes]:
    docs_dir = Path(DOCS_DIR)
    files = {
        f"{version}/{path.relative_to(docs_dir).as_posix()}": read_page(path)
        for path in sorted(docs_dir.rglob("*.md"))
    }
    if version == ROOT_VERSION:
        files["llms.txt"] = Path(OUTPUT_PATH).read_bytes()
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
