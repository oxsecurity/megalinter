#!/usr/bin/env python3
# Agent skills (skills/) are installed from the main branch: they must work with MegaLinter
# 10.2.0 and every later version. See .claude/rules/agent-skills.md
import os
import re
import unittest
from glob import glob

from megalinter import utilstest
from megalinter.removed_linters import REMOVED_LINTERS

ROOT_DIR = utilstest.get_root_dir()
SKILLS_DIR = os.path.join(ROOT_DIR, "skills")
DOCS_DIR = os.path.join(ROOT_DIR, "docs")
GUIDES_DIR = os.path.join(SKILLS_DIR, "megalinter-fix", "linters")
OPTIONS_FILE = os.path.join(ROOT_DIR, "mega-linter-runner", "lib", "options.js")

OPTIONS_10_2_0 = set("""
    codetotal
    codetotal-url
    container-engine
    container-name
    custom-flavor-linters
    custom-flavor-setup
    dashboards-folder
    debug
    env
    filesonly
    fix
    flavor
    help
    image
    install
    json
    linter
    list-vars
    no-remove-container
    no-user-map
    nodockerpull
    path
    platform
    prerun
    prompt
    release
    remove-container
    setup-ci
    setup-copy-paste
    setup-dashboards
    setup-default-branch
    setup-ox
    setup-spelling-mistakes
    setup-validate-all-code-base
    timeout
    upgrade
    upload-dashboards
    user-map
    version
""".split())
# Removed after 10.2.0, but already disabled in it: they never had a fix guide
REMOVED_WITHOUT_GUIDE = {"COFFEE_COFFEELINT", "GRAPHQL_GRAPHQL_SCHEMA_LINTER"}

COMMAND_REGEX = re.compile(
    r"(<runner>|mega-linter-runner(?:@[\w.-]+)?)((?: [^`\n|&(]*)?)"
)
OPTION_REGEX = re.compile(r"(?<=\s)--(?:no-(?=prompt))?([a-z][a-z-]+)")
SITE_LINK_REGEX = re.compile(r"https://megalinter\.io(/[^\s<>()\"'`|]*)")
# Written by .automation/build.py. The page of a new linter is not in docs/ yet
GENERATED_BLOCK_REGEX = re.compile(
    r"<!-- generated-descriptor-info-start -->.*?generated-descriptor-info-end -->",
    re.DOTALL,
)


def list_heading_anchors(path):
    with open(path, encoding="utf-8") as file:
        headings = re.findall(r"^#+ (.+)$", file.read(), re.MULTILINE)
    return {
        re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", heading).strip().lower())
        for heading in headings
    }


def find_site_link_problem(link):
    path, _, anchor = link.partition("#")
    version, _, page = path.strip("/").partition("/")
    if version == "" or re.fullmatch(r"\d+\.\d+\.\d+", version):
        return None
    if version != "beta":
        return "must start with /beta/"
    page_file = os.path.join(DOCS_DIR, page if page.endswith(".html") else f"{page}.md")
    if not os.path.isfile(page_file):
        return "no such page in docs/"
    if anchor != "" and anchor not in list_heading_anchors(page_file):
        return "no such section in the page"
    return None


def list_runner_commands(text):
    # A command can continue on the next line
    return COMMAND_REGEX.findall(re.sub(r"\\\n\s*", " ", text))


@unittest.skipUnless(os.path.isdir(SKILLS_DIR), "the skills are not in this checkout")
class AgentSkillsTest(unittest.TestCase):
    def list_unsupported_options(self, text, known_options):
        problems = []
        for runner, arguments in list_runner_commands(text):
            for option in OPTION_REGEX.findall(arguments):
                if option not in known_options:
                    problems.append(f"{runner}: unknown option --{option}")
                elif option not in OPTIONS_10_2_0 and runner in (
                    "mega-linter-runner",
                    "mega-linter-runner@latest",
                ):
                    problems.append(f"{runner}: --{option} is not in 10.2.0")
        return problems

    def test_runner_options_work_since_10_2_0(self):
        with open(OPTIONS_FILE, encoding="utf-8") as file:
            known_options = set(re.findall(r'option: "([^"]+)"', file.read()))
        problems = []
        for path in glob(os.path.join(SKILLS_DIR, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as file:
                for problem in self.list_unsupported_options(
                    file.read(), known_options
                ):
                    problems.append(f"{os.path.relpath(path, SKILLS_DIR)}: {problem}")
        self.assertEqual([], problems)

    def test_recent_option_without_guard_is_found(self):
        known_options = OPTIONS_10_2_0 | {"native"}
        for command, expected in (
            ("`npx mega-linter-runner --native`", 1),
            ("npx mega-linter-runner@latest --fix \\\n  --native", 1),
            ("`npx mega-linter-runner --unknown`", 1),
            ("`npx mega-linter-runner@beta --native`", 0),
            ("`<runner> --native`", 0),
            ("`npx mega-linter-runner --fix`", 0),
        ):
            with self.subTest(command=command):
                self.assertEqual(
                    expected,
                    len(self.list_unsupported_options(command, known_options)),
                )

    def test_site_links_open(self):
        problems = []
        for path in glob(os.path.join(SKILLS_DIR, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as file:
                text = GENERATED_BLOCK_REGEX.sub("", file.read())
            for link in SITE_LINK_REGEX.findall(text):
                link = link.rstrip(".,:;")
                problem = find_site_link_problem(link)
                if problem is not None:
                    problems.append(
                        f"{os.path.relpath(path, SKILLS_DIR)}: {link}: {problem}"
                    )
        self.assertEqual([], problems)

    def test_dead_site_link_is_found(self):
        for link, expected in (
            ("/", None),
            ("/10.2.0/descriptors/rst_rstfmt/", None),
            ("/beta/flavors/", None),
            ("/beta/json-schemas/descriptor.html", None),
            ("/beta/install-native/#pre-commit-hook", None),
            ("/flavors/", "must start with /beta/"),
            ("/latest/install-native/", "must start with /beta/"),
            ("/beta/unknown/", "no such page in docs/"),
            ("/beta/install-native/#unknown", "no such section in the page"),
        ):
            with self.subTest(link=link):
                self.assertEqual(expected, find_site_link_problem(link))

    def test_linters_removed_after_10_2_0_keep_their_guide(self):
        for key, info in REMOVED_LINTERS.items():
            version = tuple(int(part) for part in info["removed_in"].split("."))
            if version <= (10, 2, 0) or key in REMOVED_WITHOUT_GUIDE:
                continue
            with self.subTest(linter=key):
                path = os.path.join(GUIDES_DIR, f"{key.lower()}.md")
                self.assertTrue(os.path.isfile(path), f"missing guide {path}")
