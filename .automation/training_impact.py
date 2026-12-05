#!/usr/bin/env python3
# Names the labs of the MegaLinter training that a change of this repository can break
#
#   python .automation/training_impact.py [--base main] [--training-dir ../megalinter-training] [--json]
#
# It reads training-manifest.json of the sibling megalinter-training clone: every lab lists what it
# relies on (variables, runner options, skills, linters, reporters, ci, docs, hooks), and the
# manifest holds the reverse index. The diff of the current work against the base is searched for
# those names. It is a helper, not an oracle: it can not see a behavior that changed under an
# unchanged name (see .claude/skills/training-impact/SKILL.md)
import argparse
import fnmatch
import json
import logging
import os
import re
import subprocess
import sys

REPO_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TRAINING_DIR = os.path.join(os.path.dirname(REPO_HOME), "megalinter-training")

CATEGORIES = [
    "variables",
    "runner_options",
    "skills",
    "linters",
    "reporters",
    "ci",
    "docs",
    "hooks",
]
UPPER_TOKEN_REGEX = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
OPTION_REGEX = re.compile(r"(?<![\w-])--[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
HOOK_ID_REGEX = re.compile(r"^\s*-?\s*id:\s*(\S+)")
HEADING_REGEX = re.compile(r"^#{1,6}\s+(.+?)\s*$")
DIFF_HEADER_REGEX = re.compile(r"^diff --git ")
CHANGED_FILE_REGEX = re.compile(
    r"^(?:\+\+\+ b/|--- a/|rename from |rename to )(.+?)\t?$"
)
SKILL_PATH_REGEX = re.compile(r"^skills/([^/]+)/")
DOC_PATH_REGEX = re.compile(r"^docs/([^/]+)\.md$")
REPORTER_PATH_REGEX = re.compile(r"^megalinter/reporters/(\w+?)Reporter\.py$")
DESCRIPTOR_PATH_REGEX = re.compile(
    r"^megalinter/descriptors/([a-z0-9_]+)\.megalinter-descriptor\.yml$"
)
SHARED_LINTER_PATH_REGEX = re.compile(
    r"^megalinter/descriptors/shared/([a-z0-9-]+)\.megalinter-linter\.yml$"
)
LINTER_DOCKERFILE_PATH_REGEX = re.compile(r"^linters/([a-z0-9_]+)/")
# Tests and fixtures name linters and variables as data: changing them changes nothing a learner sees
TEST_PATH_REGEX = re.compile(
    r"^(megalinter/tests/|mega-linter-runner/test/|\.automation/test/)"
)
# Shared linter definitions whose linter key name differs from the file name
SHARED_LINTER_NAMES = {"eslint": "ES"}
CI_TEMPLATES = {
    "mega-linter-runner/generators/mega-linter/templates/mega-linter.yml": "gitHubActions",
    "mega-linter-runner/generators/mega-linter/templates/.gitlab-ci.yml": "gitLabCI",
    "mega-linter-runner/generators/mega-linter/templates/azure-pipelines.yml": "azure",
    "mega-linter-runner/generators/mega-linter/templates/bitbucket-pipelines.yml": "bitbucket",
    "mega-linter-runner/generators/mega-linter/templates/Jenkinsfile": "jenkins",
    "mega-linter-runner/generators/mega-linter/templates/.drone.yml": "droneCI",
    "mega-linter-runner/generators/mega-linter/templates/concourse-task.yml": "concourse",
}
CI_DOCS = {
    "install-github": "gitHubActions",
    "install-gitlab": "gitLabCI",
    "install-azure": "azure",
    "install-bitbucket": "bitbucket",
    "install-jenkins": "jenkins",
    "install-drone": "droneCI",
    "install-concourse": "concourse",
}


def slugify(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def empty_touched() -> dict[str, set[str]]:
    return {category: set() for category in CATEGORIES}


def extract_touched(diff_text: str) -> dict[str, set[str]]:
    touched = empty_touched()
    current_file = ""
    in_header = False
    for line in diff_text.splitlines():
        if DIFF_HEADER_REGEX.match(line):
            in_header = True
            continue
        if in_header:
            # A deleted or renamed file is named only by its old path: a removed doc page breaks a link
            file_match = CHANGED_FILE_REGEX.match(line)
            if file_match:
                current_file = file_match.group(1)
                add_file_names(touched, current_file)
            if line.startswith("@@"):
                in_header = False
            continue
        if not (line.startswith("+") or line.startswith("-")):
            continue
        if TEST_PATH_REGEX.match(current_file):
            continue
        content = line[1:]
        touched["variables"].update(UPPER_TOKEN_REGEX.findall(content))
        touched["linters"].update(UPPER_TOKEN_REGEX.findall(content))
        touched["runner_options"].update(OPTION_REGEX.findall(content))
        hook_match = HOOK_ID_REGEX.match(content)
        if hook_match and current_file.endswith(".pre-commit-hooks.yaml"):
            touched["hooks"].add(hook_match.group(1))
        skill_match = SKILL_PATH_REGEX.match(current_file)
        heading_match = HEADING_REGEX.match(content)
        if skill_match and heading_match and current_file.endswith(".md"):
            touched["skills"].add(
                f"{skill_match.group(1)}#{slugify(heading_match.group(1))}"
            )
    return touched


def add_file_names(touched: dict[str, set[str]], path: str) -> None:
    skill_match = SKILL_PATH_REGEX.match(path)
    if skill_match:
        touched["skills"].add(skill_match.group(1))
    doc_match = DOC_PATH_REGEX.match(path)
    if doc_match:
        slug = doc_match.group(1)
        touched["docs"].add(slug)
        if slug in CI_DOCS:
            touched["ci"].add(CI_DOCS[slug])
    reporter_match = REPORTER_PATH_REGEX.match(path)
    if reporter_match:
        touched["reporters"].add(reporter_match.group(1))
    if path in CI_TEMPLATES:
        touched["ci"].add(CI_TEMPLATES[path])
    # A descriptor, a shared definition or a linter Dockerfile changes the linters it defines
    # (version, arguments, rules) without naming their keys: the silent case of the seeds
    descriptor_match = DESCRIPTOR_PATH_REGEX.match(path)
    if descriptor_match:
        touched["linters"].add(f"{descriptor_match.group(1).upper()}_*")
    shared_match = SHARED_LINTER_PATH_REGEX.match(path)
    if shared_match:
        name = shared_match.group(1)
        name = SHARED_LINTER_NAMES.get(name, name.replace("-", "_").upper())
        touched["linters"].add(f"*_{name}")
    dockerfile_match = LINTER_DOCKERFILE_PATH_REGEX.match(path)
    if dockerfile_match:
        touched["linters"].add(dockerfile_match.group(1).upper())
    if path == ".pre-commit-hooks.yaml":
        touched["hooks"].add("*")


def expand_patterns(values: set[str], known: list[str]) -> set[str]:
    expanded: set[str] = set()
    for value in values:
        if "*" in value:
            expanded.update(key for key in known if fnmatch.fnmatchcase(key, value))
        else:
            expanded.add(value)
    return expanded


def find_impacts(
    touched: dict[str, set[str]], manifest: dict
) -> dict[str, dict[str, list[str]]]:
    reverse_index = manifest.get("reverseIndex", {})
    impacts: dict[str, dict[str, list[str]]] = {}
    for category in CATEGORIES:
        index = reverse_index.get(category, {})
        # Reporter files and the manifest do not always agree on the case (GithubComment / GitHubComment)
        lower_index = {key.lower(): key for key in index}
        values = expand_patterns(touched.get(category, set()), list(index))
        for value in sorted(values):
            labs = list(index.get(lower_index.get(value.lower(), value), []))
            if category == "skills" and "#" in value:
                labs = sorted(set(labs) | set(index.get(value.split("#")[0], [])))
            if labs:
                impacts.setdefault(category, {})[value] = labs
    return impacts


def find_silent_risks(touched: dict[str, set[str]], manifest: dict) -> list[dict]:
    seeds = manifest.get("seeds", [])
    linters = expand_patterns(
        touched["linters"], [seed.get("linter", "") for seed in seeds]
    )
    return [seed for seed in seeds if seed.get("linter") in linters]


def affected_labs(
    impacts: dict[str, dict[str, list[str]]], risks: list[dict]
) -> list[str]:
    labs: set[str] = set()
    for values in impacts.values():
        for lab_ids in values.values():
            labs.update(lab_ids)
    for risk in risks:
        labs.update(risk.get("labs", []))
    return sorted(labs, key=lab_sort_key)


def lab_sort_key(lab_id: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", lab_id)]


def translations_of(manifest: dict, lab_ids: list[str]) -> dict[str, list[str]]:
    result = {}
    for lab in manifest.get("labs", []):
        if lab.get("id") in lab_ids:
            files = [lab.get("file", "")]
            files += [
                t.get("file", "") for t in (lab.get("translations") or {}).values()
            ]
            result[lab["id"]] = [f for f in files if f]
    return result


def read_diff(base: str) -> str:
    # Diff from the fork point, not from the tip of base: the commits base gained since (or a stale
    # local base) are not part of the change. The working tree is compared, so uncommitted work counts
    fork_point = subprocess.run(
        ["git", "merge-base", base, "HEAD"],
        cwd=REPO_HOME,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    result = subprocess.run(
        ["git", "diff", "--unified=0", "--no-color", fork_point],
        cwd=REPO_HOME,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


def load_manifest(training_dir: str) -> dict | None:
    manifest_path = os.path.join(training_dir, "training-manifest.json")
    if not os.path.isfile(manifest_path):
        return None
    with open(manifest_path, encoding="utf-8") as manifest_file:
        return json.load(manifest_file)


def build_report(touched: dict, manifest: dict) -> dict:
    impacts = find_impacts(touched, manifest)
    risks = find_silent_risks(touched, manifest)
    labs = affected_labs(impacts, risks)
    return {
        "labs": labs,
        "files": translations_of(manifest, labs),
        "impacts": impacts,
        "silent_risks": risks,
    }


def log_report(report: dict) -> None:
    if not report["labs"]:
        logging.info(
            "Training impact: none found by name (judge the behavior changes by hand)"
        )
        return
    logging.info("Training impact: " + ", ".join(report["labs"]))
    for category, values in report["impacts"].items():
        for value, lab_ids in values.items():
            logging.info(f"  {category} {value}: {', '.join(lab_ids)}")
    for risk in report["silent_risks"]:
        logging.warning(
            f"  silent risk: seed {risk.get('id')} ({risk.get('linter')}) may stop firing, "
            f"labs {', '.join(risk.get('labs', []))}"
        )
    for lab_id, files in report["files"].items():
        logging.info(f"  {lab_id}: {', '.join(files)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="main")
    parser.add_argument("--training-dir", default=DEFAULT_TRAINING_DIR)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    manifest = load_manifest(args.training_dir)
    if manifest is None:
        logging.error(
            f"{args.training_dir}/training-manifest.json not found: clone "
            "https://github.com/oxsecurity/megalinter-training next to this repository"
        )
        return 2
    report = build_report(extract_touched(read_diff(args.base)), manifest)
    if args.json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        log_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
