#!/usr/bin/env python3
"""
Vendor the betterleaks secret-detection ruleset used to mask secrets in linter
outputs (see megalinter/logger.py).

Only rule ids and regexes are kept: the masking engine ignores every other
field, and the raw upstream file is ~10x larger. The regexes are adapted to
Python, whose engine backtracks unlike the one of Go (see simplify_regex). Run
from build.py during documentation builds, or standalone to refresh the file
locally.
"""

import json
import logging
import os
import sys
import tomllib
from re import _parser as re_parser  # type: ignore[attr-defined]

import requests
from megalinter.constants import (
    BETTERLEAKS_RULESET_FILE_NAME,
    BETTERLEAKS_RULESET_REPO,
    BETTERLEAKS_RULESET_VERSION,
    BETTERLEAKS_V1_RULESET_VERSION,
)
from megalinter.utils import keep_only_valid_regex_patterns

REPO_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET_FILE = (
    f"{REPO_HOME}/megalinter/descriptors/additional/{BETTERLEAKS_RULESET_FILE_NAME}"
)
SOURCE_URL_TEMPLATE = (
    f"https://raw.githubusercontent.com/{BETTERLEAKS_RULESET_REPO}/"
    "{version}/config/betterleaks.toml"
)
SOURCE_URL = SOURCE_URL_TEMPLATE.format(version=BETTERLEAKS_RULESET_VERSION)
V1_SOURCE_URL = SOURCE_URL_TEMPLATE.format(version=BETTERLEAKS_V1_RULESET_VERSION)
# The upstream ruleset has 400+ rules. A much smaller result means a truncated
# or restructured file: keeping the previous ruleset is safer than shipping a
# ruleset that would silently stop masking most secrets.
MIN_EXPECTED_RULES = 300
MIN_LITERAL_LENGTH = 3
REPEAT_OPERATORS = ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT")
# Rules that Python can not safely run even once simplified (nested quantifiers)
MAX_REJECTED_RULES = 5

# More than 100 rules of betterleaks v2 start with
# (?:(?i:<keyword>)<operator>|(?i:<constructor>))<secret>
# where <constructor> finds the secrets given to calls like "new Asana({ apiKey: ..."
# over several lines. It is linear in Go, but quadratic with Python: several seconds
# on a few kilobytes of output
OPERATOR_REGEX = r"""(?:=|>|:{1,3}=|\|\||:|=>|\?=|,)[\x60'"\s=]{0,5}"""
CONSTRUCTOR_REGEX_MARKER = "(?:new|create|make|init|configure|setup|async)?"
# Quadratic with Python on long lines without spaces (15 seconds for 100 KB): bounded
# to 64 characters, the maximum length of the local part of an email
EMAIL_LOCAL_PART_REGEX = "[a-z0-9_+%.-]+@"
BOUNDED_EMAIL_LOCAL_PART_REGEX = "[a-z0-9_+%.-]{1,64}@"
# Several of them can follow each other: Python tries all the ways to share the spaces
# between them (2 seconds for "<password>" and 500 spaces), unless they are possessive
SPACES_REGEX = r"[ \t]*(?:\r?\n[ \t]*)?"
POSSESSIVE_SPACES_REGEX = r"[ \t]*+(?:\r?\n[ \t]*+)?"
# First argument of the calls to a login function. Its leading spaces are already in the
# characters allowed after them: 26 seconds for 6000 tabs after the parenthesis
LOGIN_ARGUMENT_REGEX = r"\([ \t]*[^,()\r\n]{1,250}"
SIMPLE_LOGIN_ARGUMENT_REGEX = r"\([^,()\r\n]{1,250}"

# Rules of betterleaks v1 whose secrets are not all found by the rules of v2
V1_RULE_IDS = [
    "adobe-client-id",
    "devcycle-client-sdk-key",
    "devcycle-mobile-sdk-key",
    "dropbox-api-token",
    "endorlabs-api-key",
    "endorlabs-api-secret",
    "flutterwave-public-key",
    "lob-pub-api-key",
    "mailchimp-api-key",
    "mapbox-api-token",
    "pinecone-api-key.1",
    "plaid-client-id",
    "posthog-project-api-key",
    "tailscale-api-key.1",
]


def find_group_end(regex, start) -> int:
    depth = 0
    in_class = False
    position = start
    while position < len(regex):
        char = regex[position]
        if char == "\\":
            position += 1
        elif in_class:
            in_class = char != "]"
        elif char == "[":
            in_class = True
            # A closing bracket in first position is a character of the class
            if regex.startswith("^", position + 1):
                position += 1
            if regex.startswith("]", position + 1):
                position += 1
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return position
        position += 1
    return -1


def simplify_regex(regex) -> str:
    return (
        remove_constructor_alternative(regex)
        .replace(EMAIL_LOCAL_PART_REGEX, BOUNDED_EMAIL_LOCAL_PART_REGEX)
        .replace(SPACES_REGEX, POSSESSIVE_SPACES_REGEX)
        .replace(LOGIN_ARGUMENT_REGEX, SIMPLE_LOGIN_ARGUMENT_REGEX)
    )


# Keep only the first alternative, <keyword><operator>, the form used by v1
def remove_constructor_alternative(regex) -> str:
    alternative = regex.find(OPERATOR_REGEX + "|(?i:")
    start = regex.find("(?:(?i:")
    if alternative < 0 or start < 0 or start > alternative:
        return regex
    first_alternative_end = alternative + len(OPERATOR_REGEX)
    group_end = find_group_end(regex, start)
    if find_group_end(regex, first_alternative_end + 1) != group_end - 1:
        return regex
    first_alternative = regex[start:first_alternative_end].removeprefix("(?:")
    after_group = regex[group_end:].removeprefix(")")
    return regex[:start] + first_alternative + after_group


# Texts, in lower case, of which at least one is in any match of the regex: a rule can
# be skipped when the output contains none of them, which is much faster than running
# its regex. An empty list means that the regex must always be run
def find_required_literals(regex) -> list[str]:
    valid_patterns = keep_only_valid_regex_patterns([regex])
    if len(valid_patterns) == 0:
        return []
    return sorted(find_sequence_literals(re_parser.parse(valid_patterns[0])))


def find_sequence_literals(sequence) -> set[str]:
    candidates = []
    text = ""
    for operator_code, argument in sequence:
        operator = str(operator_code)
        if operator == "LITERAL":
            text += chr(argument).lower()
            continue
        candidates += [{text}]
        text = ""
        if operator == "SUBPATTERN":
            candidates += [find_sequence_literals(argument[3])]
        elif operator == "BRANCH":
            branches = [find_sequence_literals(branch) for branch in argument[1]]
            if all(branches):
                candidates += [set().union(*branches)]
        elif operator in REPEAT_OPERATORS and argument[0] > 0:
            candidates += [find_sequence_literals(argument[2])]
    candidates += [{text}]
    # The longest texts are the least likely to be in an output by chance
    candidates = [
        candidate
        for candidate in candidates
        if candidate and min(map(len, candidate)) >= MIN_LITERAL_LENGTH
    ]
    return max(candidates, key=lambda c: min(map(len, c)), default=set())


def fetch_rules(url):
    try:
        response = requests.get(url, timeout=30)
    except Exception as e:
        logging.warning(
            f"Could not fetch betterleaks ruleset, keeping current file: {e}"
        )
        return None
    if response.status_code != 200:
        logging.warning(
            "Could not fetch betterleaks ruleset "
            f"(HTTP {response.status_code}), keeping current file"
        )
        return None
    try:
        upstream_config = tomllib.loads(response.text)
    except tomllib.TOMLDecodeError as e:
        logging.warning(
            f"betterleaks ruleset is not valid TOML, keeping current file: {e}"
        )
        return None
    return [
        {"id": rule["id"], "regex": simplify_regex(rule["regex"])}
        for rule in upstream_config.get("rules", [])
        if rule.get("id") and rule.get("regex")
    ]


def render_ruleset(rules) -> str:
    lines = [
        f"# Minified from {SOURCE_URL}",
        f"# and, for the rules with a -v1 suffix, from {V1_SOURCE_URL}",
        "# Generated by .automation/vendor_betterleaks_ruleset.py - do not edit manually.",
        "# betterleaks is MIT licensed - Copyright (c) 2026 Zachary Rice",
        "",
    ]
    for rule in rules:
        lines += [
            "[[rules]]",
            f'id = "{rule["id"]}"',
            f"regex = '''{rule['regex']}'''",
            f"literals = {json.dumps(find_required_literals(rule['regex']))}",
            "",
        ]
    return "\n".join(lines)


def vendor() -> bool:
    logging.info(f"Vendoring betterleaks ruleset from {SOURCE_URL}")
    rules = fetch_rules(SOURCE_URL)
    if rules is None:
        return False
    v1_rules = fetch_rules(V1_SOURCE_URL)
    if v1_rules is None:
        return False
    if len(rules) < MIN_EXPECTED_RULES:
        logging.warning(
            f"betterleaks ruleset has only {len(rules)} usable rules "
            f"(expected at least {MIN_EXPECTED_RULES}), keeping current file"
        )
        return False
    if not any(rule["id"] == "generic-api-key" for rule in rules):
        logging.warning(
            "betterleaks ruleset does not contain the generic-api-key rule, "
            "keeping current file"
        )
        return False

    if any(CONSTRUCTOR_REGEX_MARKER in rule["regex"] for rule in rules):
        logging.warning(
            "betterleaks changed the regexes that simplify_regex adapts to Python, "
            "keeping current file"
        )
        return False
    rejected_rule_ids = [
        rule["id"]
        for rule in rules
        if len(keep_only_valid_regex_patterns([rule["regex"]])) == 0
    ]
    if len(rejected_rule_ids) > MAX_REJECTED_RULES:
        logging.warning(
            f"Python can not safely run {len(rejected_rule_ids)} betterleaks rules "
            f"(expected at most {MAX_REJECTED_RULES}), keeping current file: "
            f"{', '.join(rejected_rule_ids)}"
        )
        return False
    if len(rejected_rule_ids) > 0:
        logging.info(f"Rules not used to mask secrets: {', '.join(rejected_rule_ids)}")
    rules += [
        {"id": f"{rule['id']}-v1", "regex": rule["regex"]}
        for rule in v1_rules
        if rule["id"] in V1_RULE_IDS
    ]

    content = render_ruleset(rules)
    if os.path.isfile(TARGET_FILE):
        with open(TARGET_FILE, "r", encoding="utf-8") as previous_file:
            if previous_file.read() == content:
                logging.info(f"betterleaks ruleset is up to date ({len(rules)} rules)")
                return False

    with open(TARGET_FILE, "w", encoding="utf-8") as target_file:
        target_file.write(content)
    logging.info(
        f"Updated {BETTERLEAKS_RULESET_FILE_NAME} from "
        f"{BETTERLEAKS_RULESET_VERSION} ({len(rules)} rules)"
    )
    return True


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    vendor()
