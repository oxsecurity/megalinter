#!/usr/bin/env python
"""Generate docs/llms.txt (https://llmstxt.org), the map of the documentation for LLMs.

The pages come from the menu of mkdocs.yml, and their descriptions from their front matter.
The links are the Markdown pages, published on the site by publish_docs_markdown.py.
Run with --check to fail, without writing anything, when docs/llms.txt is not up to date.
"""

from __future__ import annotations

import logging
import os
import re
import sys

import yaml

REPO_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS_DIR = os.path.join(REPO_HOME, "docs")
OUTPUT_PATH = os.path.join(DOCS_DIR, "llms.txt")
# Always beta: these pages are the most up to date
DOC_URL = "https://megalinter.io/beta/"
MAIN_SECTION = "Main pages"
# Entries of the menu that a LLM can skip when it needs a shorter context
OPTIONAL_ENTRIES = (
    "Flavors",
    "They talk about MegaLinter",
    "They use MegaLinter",
    "List of linters",
    "Linter Plugins",
    "Special thanks",
    "Sponsoring",
    "Badge",
    "Contribute",
    "Changelog",
)

INTRODUCTION = """# MegaLinter

> MegaLinter is a free and open source tool (AGPL-3.0) that runs more than 100 linters, \
formatters and security scanners on a whole repository, in CI jobs or on a machine.

- **In CI jobs**, MegaLinter is recommended with its Docker images: GitHub Actions, \
GitLab CI, Azure Pipelines, Bitbucket Pipelines, Jenkins and others
- **On a machine**, it is recommended in native mode (beta), without Docker: the linters are installed on demand
- It has no server: everything runs on the machine of the user or in their own CI
- To set it up in a repository: `npx mega-linter-runner --install`
- Its configuration is in the file `.mega-linter.yml`, at the root of the repository
- Source code: <https://github.com/oxsecurity/megalinter>

The links below are Markdown pages of the beta version, the most up to date. \
They can describe features newer than the latest release. \
For the released version, open the HTML page: `beta/quick-start.md` becomes `latest/quick-start/`.
"""


class MkdocsLoader(yaml.SafeLoader):
    pass


# mkdocs.yml contains !!python/name tags, not needed here
MkdocsLoader.add_multi_constructor("", lambda loader, suffix, node: None)


def list_pages(entries: list, parents: tuple = ()) -> list:
    pages = []
    for entry in entries:
        for title, target in entry.items():
            if isinstance(target, list):
                pages += list_pages(target, (*parents, title))
            elif re.fullmatch(r"[\w./-]+\.md", target):
                if os.path.isfile(os.path.join(DOCS_DIR, target)):
                    pages.append((parents, title, target))
                else:
                    logging.warning(f"docs/{target} is in the menu but does not exist")
    return pages


def read_description(page: str) -> str:
    with open(os.path.join(DOCS_DIR, page), encoding="utf-8") as file:
        front_matter = re.match(r"---\n(.*?)\n---\n", file.read(), re.DOTALL)
    if front_matter is None:
        return ""
    description = re.search(r"^description: (.+)$", front_matter[1], re.MULTILINE)
    return description[1].strip().strip("\"'") if description else ""


def build_llms_txt() -> str:
    with open(os.path.join(REPO_HOME, "mkdocs.yml"), encoding="utf-8") as file:
        nav = yaml.load(file, MkdocsLoader)["nav"]  # nosec B506
    unknown = set(OPTIONAL_ENTRIES) - {title for entry in nav for title in entry}
    if unknown:
        raise ValueError(f"OPTIONAL_ENTRIES not in the menu: {sorted(unknown)}")
    sections: dict[str, list[str]] = {MAIN_SECTION: []}
    optional: list[str] = []
    for parents, title, page in list_pages(nav):
        section = parents[0] if parents else MAIN_SECTION
        # Linters have the same name in several languages
        label = f"{parents[-1]}: {title}" if len(parents) > 2 else title
        description = read_description(page)
        line = f"- [{label}]({DOC_URL}{page})"
        if description:
            line += f": {description}"
        if (parents[0] if parents else title) in OPTIONAL_ENTRIES:
            optional.append(line)
        else:
            sections.setdefault(section, []).append(line)
    sections["Optional"] = optional
    blocks = [INTRODUCTION]
    for section, lines in sections.items():
        blocks.append(f"## {section}\n\n" + "\n".join(lines) + "\n")
    return "\n".join(blocks)


def generate() -> None:
    with open(OUTPUT_PATH, "w", encoding="utf-8", newline="\n") as file:
        file.write(build_llms_txt())
    logging.info(f"Generated {OUTPUT_PATH}")


def is_up_to_date() -> bool:
    if not os.path.isfile(OUTPUT_PATH):
        return False
    with open(OUTPUT_PATH, encoding="utf-8") as file:
        return file.read() == build_llms_txt()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if "--check" in sys.argv[1:]:
        if not is_up_to_date():
            logging.error(
                "docs/llms.txt is not up to date: "
                "run python .automation/generate_llms_txt.py and commit it"
            )
            sys.exit(1)
        logging.info("docs/llms.txt is up to date")
    else:
        generate()
