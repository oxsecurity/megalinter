#!/usr/bin/env python3
# Checks of the release skill. See SKILL.md
#
#   release.py status            says which step of the release comes next
#   release.py beta              are the beta images, copied by the release, built from main?
#   release.py notes vX.Y.Z      writes the release notes from CHANGELOG.md and the pull requests
#   release.py commit vX.Y.Z     checks the release commit and its tag before they are pushed
#   release.py runs vX.Y.Z       deployments of the release, and the runs that take their runners
#   release.py published vX.Y.Z  checks what users can download: images, npm, PyPI, tags, documentation
#   release.py smoke vX.Y.Z      writes the files of the test repository of the released version
#
# Nothing is pushed, approved, cancelled or published from here. Exit code 1: something is not ready
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SKILLS, "e2e", "scripts"))

import gh_cli  # noqa: E402

REPOSITORY = "oxsecurity/megalinter"
SITE = "https://megalinter.io"
VERSION_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
NOTES_MAX_LENGTH = 125000  # limit of GitHub for the text of a release
LINTER_VERSIONS = "Linter versions upgrades"
PACKAGE_WORKFLOWS = ("Deploy MegaLinter to PyPI", "Deploy mega-linter-runner")
RELEASE_WORKFLOWS = (
    "Build & Deploy - RELEASE",
    "Build & Deploy - RELEASE - Flavors",
    "Build & Deploy - Release linters",
    "Keep GitHub tag versions up-to-date",
)
ACTIVE = ("queued", "in_progress", "waiting", "pending", "requested")
MANIFESTS = ", ".join(
    f"application/vnd.{kind}+json"
    for kind in (
        "oci.image.index.v1",
        "docker.distribution.manifest.list.v2",
        "oci.image.manifest.v1",
        "docker.distribution.manifest.v2",
    )
)
PULL_REQUEST_RE = re.compile(
    r"^\* (.*) by @(\S+) in https://github\.com/[^/]+/[^/]+/pull/(\d+)$", re.M
)
BANNER = (
    "https://raw.githubusercontent.com/oxsecurity/megalinter/main/docs/assets/images"
    "/ox-banner-light.png"
)
NOTES_END = (
    f"[![MegaLinter is provided by OX Security]({BANNER})]"
    "(https://www.ox.security/?ref=megalinter)\n\n"
    "⭐ If MegaLinter is useful to you, please [give it a star on GitHub]"
    f"(https://github.com/{REPOSITORY}/stargazers), it helps the project a lot!"
)


class Checks:
    def __init__(self):
        self.failed = 0

    def add(self, is_ok, text):
        print(f"{'OK  ' if is_ok else 'FAIL'} {text}")
        self.failed += not is_ok
        return is_ok


class NoCredentialsOnRedirect(urllib.request.HTTPRedirectHandler):
    # ghcr.io redirects to a storage that refuses its token
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return urllib.request.Request(newurl)


OPENER = urllib.request.build_opener(NoCredentialsOnRedirect)


# (HTTP status, headers, body). Status 0: no answer after two tries
def fetch(url, headers=None):
    headers = {"Cache-Control": "no-cache", "User-Agent": "release-check"} | (
        headers or {}
    )
    for _ in range(2):
        try:
            request = urllib.request.Request(url, headers=headers)
            with OPENER.open(request, timeout=30) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, b""
        except OSError:
            continue
    return 0, {}, b""


def fetch_json(url, headers=None):
    status, _, body = fetch(url, headers)
    return json.loads(body) if status == 200 else None


def in_parallel(function, items, workers=12):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(function, items))


def git(*args, **options):
    return gh_cli.git(None, *args, **options).strip()


# Two commands of this script at the same time can not both update the same reference
def fetch_git(*args):
    for attempt in range(5):
        try:
            return gh_cli.git(None, "fetch", "--quiet", *args)
        except RuntimeError:
            if attempt == 4:
                raise
            time.sleep(2)


def git_show(ref, path):
    return gh_cli.git(None, "show", f"{ref}:{path}")


def major_tag(version):
    return f"v{VERSION_RE.match(version)[1]}"


# ---- Images


def flavors(ref):
    names = json.loads(git_show(ref, "megalinter/descriptors/all_flavors.json"))
    return [name for name in names if name not in ("all", "none")]


def main_images(ref):
    return ["megalinter", "megalinter-custom-flavor-builder"] + [
        f"megalinter-{flavor}" for flavor in flavors(ref)
    ]


def linter_images(ref):
    matrix = json.loads(git_show(ref, ".automation/generated/linters_matrix.json"))
    linters = {linter for platform in matrix.values() for linter in platform}
    return [f"megalinter-only-{linter}" for linter in sorted(linters)]


def image_access(name):
    url = f"https://ghcr.io/token?scope=repository:oxsecurity/{name}:pull"
    token = (fetch_json(url) or {}).get("token", "")
    return (
        f"https://ghcr.io/v2/oxsecurity/{name}",
        {"Authorization": f"Bearer {token}", "Accept": MANIFESTS},
    )


def image_digests(name, tags):
    base, headers = image_access(name)
    answers = [fetch(f"{base}/manifests/{tag}", headers) for tag in tags]
    return [
        answer[1].get("Docker-Content-Digest") if answer[0] == 200 else None
        for answer in answers
    ]


# Commits that the platforms of an image were built from
def image_revisions(name, tag):
    base, headers = image_access(name)
    manifest = fetch_json(f"{base}/manifests/{tag}", headers)
    if manifest is None:
        return set()
    platforms = [
        fetch_json(f"{base}/manifests/{item['digest']}", headers)
        for item in manifest.get("manifests", [])
        if item["platform"]["architecture"] != "unknown"
    ] or [manifest]
    revisions = set()
    for platform in platforms:
        digest = ((platform or {}).get("config") or {}).get("digest")
        blob = fetch_json(f"{base}/blobs/{digest}", headers) or {}
        labels = (blob.get("config") or {}).get("Labels") or {}
        revisions.add(labels.get("org.opencontainers.image.revision") or "unknown")
    return revisions


# ---- GitHub Actions


def active_runs():
    answers = in_parallel(
        lambda status: gh_cli.api(
            f"repos/{REPOSITORY}/actions/runs?status={status}&per_page=100"
        ),
        ACTIVE,
    )
    runs = {run["id"]: run for answer in answers for run in answer["workflow_runs"]}
    return sorted(runs.values(), key=lambda run: run["created_at"])


# The release starts the workflows of its tag, and dispatches the packages on main, which is then
# at the release commit. The same workflows publish the beta of the other commits
def is_release_run(run, version, commit):
    if run["event"] == "release":
        return run["head_branch"] == version
    return (
        run["event"] == "workflow_dispatch"
        and run["name"] in PACKAGE_WORKFLOWS
        and run["head_sha"] == commit
    )


# (last run of each workflow of the release, workflows that did not start)
def release_runs(version):
    commit = git("rev-parse", f"{version}^{{commit}}")
    answer = gh_cli.api(
        f"repos/{REPOSITORY}/actions/runs?head_sha={commit}&per_page=100"
    )
    runs = {}
    for run in sorted(answer["workflow_runs"], key=lambda item: item["created_at"]):
        if is_release_run(run, version, commit):
            runs[run["name"]] = run
    missing = [
        name for name in RELEASE_WORKFLOWS + PACKAGE_WORKFLOWS if name not in runs
    ]
    return list(runs.values()), missing


# [(conclusion, or status while it runs, name)]
def run_jobs(run):
    jobs = gh_cli.gh(
        *["api", "--paginate"],
        f"repos/{REPOSITORY}/actions/runs/{run['id']}/jobs?per_page=100",
        *["--jq", '.jobs[] | "\\(.conclusion // .status)|\\(.name)"'],
    )
    return [job.split("|", 1) for job in jobs.splitlines() if job]


def describe_run(run):
    return (
        f"{run['name']} ({run['status']}, {run['head_branch']}, "
        f"{run['created_at'][5:16].replace('T', ' ')} UTC) {run['html_url']}"
    )


def github_release(version):
    answer = gh_cli.api(f"repos/{REPOSITORY}/releases/tags/{version}", check=False)
    return answer if answer and not answer.get("draft") else None


# ---- Texts


def changelog_entry(changelog, version):
    match = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)",
        changelog.replace("\r\n", "\n"),
        re.M | re.S,
    )
    return match[1].strip("\n") if match else None


# The changelog is a list of sections: each one becomes a heading. The upgraded linters are
# replaced by a link, as they are often a hundred lines
def entry_to_notes(entry):
    lines = []
    section = upgraded = None
    for line in entry.split("\n"):
        if line.startswith("- "):
            section = line[2:].strip()
            if section.startswith(LINTER_VERSIONS):
                upgraded = 0
            else:
                lines += ["", f"### {section}", ""]
        elif section and section.startswith(LINTER_VERSIONS):
            upgraded += line.startswith("  - ")
        elif not line.strip():
            if lines and lines[-1]:
                lines.append("")
        else:
            lines.append(line.removeprefix("  "))
    if upgraded:
        lines += ["", "### Linter versions", ""]
        lines.append(
            f"{upgraded} linters are upgraded: see the "
            f"[list of versions]({SITE}/latest/CHANGELOG/) in the changelog."
        )
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# {number: (author, line)} of the notes generated by GitHub, without the bots
def pull_requests(generated):
    return {
        int(match[3]): (match[2], match[0])
        for match in PULL_REQUEST_RE.finditer(generated)
        if not match[2].endswith("[bot]")
    }


# The contributors must be in the text with their @name: GitHub shows their pictures
def pull_requests_notes(prs, maintainers, picks):
    picked = [number for numbers in picks.values() for number in numbers]
    wrong = [number for number in picked if number not in prs]
    if wrong or len(picked) != len(set(picked)):
        raise ValueError(f"Pull requests not in this release, or given twice: {wrong}")
    community = [line for author, line in prs.values() if author not in maintainers]
    blocks = []
    if community:
        blocks += ["#### From the community"]
        blocks += ["Thank you to everyone who contributed to this version!"]
        blocks += ["\n".join(community)]
    if picks:
        blocks += ["#### Main changes"]
        for theme, numbers in picks.items():
            blocks += [f"**{theme}**", "\n".join(prs[number][1] for number in numbers)]
    return "\n\n".join(["### Pull requests", *blocks]) if blocks else ""


def build_notes(entry, generated, maintainers, picks):
    generated = generated.replace("\r\n", "\n")
    newcomers = re.search(
        r"^## New Contributors\n.*?(?=\n\n|\Z)", generated, re.M | re.S
    )
    full_changelog = re.search(r"^\*\*Full Changelog\*\*.*$", generated, re.M)
    parts = [
        "## What's Changed",
        entry_to_notes(entry),
        pull_requests_notes(pull_requests(generated), maintainers, picks),
        newcomers[0] if newcomers else "",
        NOTES_END,
        full_changelog[0] if full_changelog else "",
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


# Files that carry the version, with the text expected in each
def version_marks(version, flavor_names):
    number = version[1:]
    marks = {
        "megalinter/__about__.py": f'__version__ = "{number}"',
        "mega-linter-runner/package.json": f'"version": "{number}"',
        "action.yml": f'/megalinter:{version}"',
        "CHANGELOG.md": f"## [{version}] - ",
    }
    for flavor in flavor_names:
        marks[f"flavors/{flavor}/action.yml"] = f'/megalinter-{flavor}:{version}"'
    return marks


# Versions of the runner and of MegaLinter pinned in the native pre-commit hooks
def hook_versions(hooks):
    return set(
        re.findall(
            r"(?:mega-linter-runner@|--release(?:\n\s+- |\s+))(beta|latest|\d[\w.-]*)",
            hooks,
        )
    )


# Ways to write a folder: C:\\x, C:\x, C:/x, and /c/x for Git Bash
def folder_forms(folder):
    slashes = folder.replace("\\", "/").rstrip("/")
    forms = {slashes, slashes.replace("/", "\\"), slashes.replace("/", "\\\\")}
    if re.match(r"[A-Za-z]:/", slashes):
        forms.add(f"/{slashes[0]}{slashes[2:]}")
    return {form.lower() for form in forms if form}


# Added lines with a folder of this computer or a GitHub token
def private_lines(diff, folders):
    forms = set().union(*(folder_forms(folder) for folder in folders))
    token = re.compile(r"\b(gh[opsur]_[A-Za-z0-9]{30,}|github_pat_\w{30,})")
    return [
        line[:120]
        for line in diff.split("\n")
        if line.startswith("+")
        and (any(form in line.lower() for form in forms) or token.search(line))
    ]


# ---- Commands


def command_status(_args):
    # Forced: the tags vN and latest move at each release
    fetch_git("--tags", "--force", "origin", "main")
    head, main = git("rev-parse", "HEAD"), git("rev-parse", "origin/main")
    latest = gh_cli.api(f"repos/{REPOSITORY}/releases/latest")["tag_name"]
    tags = [
        tag
        for tag in git("tag", "--sort=-v:refname").split("\n")
        if VERSION_RE.match(tag)
    ]
    newest = tags[0]
    print(f"Latest GitHub release: {latest}\nNewest tag here: {newest}")
    if newest == latest:
        runs, missing = release_runs(latest)
        missing += [run["name"] for run in runs if run["conclusion"] != "success"]
        if missing:
            print(f"Next step: 8, not deployed for {latest}: {', '.join(missing)}")
            return 0
        commits = git("rev-list", "--count", f"{latest}..origin/main")
        print(f"{commits} commits on main since {latest}")
        print(f"Checkout: {'up to date with' if head == main else 'NOT at'} main")
        print("Next step: 1 to start a release, 9 to check the last one")
    elif git("ls-remote", "--tags", "origin", f"refs/tags/{newest}"):
        print(
            f"Next step: 7, {newest} is pushed but its GitHub release is not published"
        )
    else:
        print(f"Next step: 6, {newest} is only on this computer: check it, then push")
    return 0


def command_beta(args):
    checks = Checks()
    fetch_git("origin", "main")
    head = git("rev-parse", "origin/main")
    checks.add(git("rev-parse", "HEAD") == head, f"checkout at main ({head[:10]})")
    # The changelog of the release stays a local change until the release build
    changes = [
        line
        for line in gh_cli.git(None, "status", "--porcelain").splitlines()
        if line != " M CHANGELOG.md"
    ]
    checks.add(
        not changes, "\n     ".join(["no local change besides CHANGELOG.md", *changes])
    )
    images = main_images("origin/main")
    if args.linters:
        images += linter_images("origin/main")
    found = in_parallel(lambda name: image_revisions(name, "beta"), images)
    by_revision = {}
    for name, revisions in zip(images, found):
        key = " and ".join(sorted(revisions)) or "not published"
        by_revision.setdefault(key, []).append(name)
    for revision, names in by_revision.items():
        listed = "" if len(names) > 6 else ": " + ", ".join(names)
        text = f"{len(names)} beta images from {revision[:80]}{listed}"
        log = ""
        if revision != head and re.fullmatch(r"[0-9a-f]{40}", revision):
            log = git("log", "--format=%h %s", f"{revision}..{head}", check=False)
        if log:
            # Only a person can say whether these commits change something in the images
            print(f"LOOK {text}. Not in them:\n     " + log.replace("\n", "\n     "))
        else:
            checks.add(revision == head, text)
    # Only one PyPI publication runs at a time: one waiting for its approval blocks the next ones
    for run in active_runs():
        if run["name"] in PACKAGE_WORKFLOWS:
            print(f"WAIT {describe_run(run)}")
    return checks.failed


def command_notes(args):
    version = args.version
    entry = changelog_entry(open("CHANGELOG.md", encoding="utf-8").read(), version)
    if entry is None:
        sys.exit(f"CHANGELOG.md has no entry for {version}: run /prepare-release first")
    previous = (
        args.previous or gh_cli.api(f"repos/{REPOSITORY}/releases/latest")["tag_name"]
    )
    # Only returns a text: nothing is created on GitHub
    generated = gh_cli.api(
        f"repos/{REPOSITORY}/releases/generate-notes",
        *["-f", f"tag_name={version}", "-f", f"previous_tag_name={previous}"],
        *["-f", "target_commitish=main"],
    )["body"]
    maintainers = args.maintainers.split(",") if args.maintainers else []
    if not maintainers:
        maintainers = [gh_cli.api("user")["login"]]
    if not (args.picks and args.out):
        for number, (author, line) in pull_requests(generated).items():
            if author in maintainers:
                print(number, line[2:].split(" by @")[0])
        print(
            "\nChoose the main ones, grouped by theme, then give them with --picks and --out"
        )
        return 0
    with open(args.picks, encoding="utf-8") as file:
        notes = build_notes(entry, generated, maintainers, json.load(file))
    with open(args.out, "w", encoding="utf-8", newline="\n") as file:
        file.write(notes)
    print(f"{args.out}: {len(notes)} characters of {NOTES_MAX_LENGTH}")
    return int(len(notes) > NOTES_MAX_LENGTH)


def command_commit(args):
    version = args.version
    checks = Checks()
    fetch_git("origin", "main")
    subject = git("log", "-1", "--format=%s", version)
    checks.add(subject == f"Release MegaLinter {version}", f"commit: {subject}")
    is_head = git("rev-parse", f"{version}^{{commit}}") == git("rev-parse", "HEAD")
    checks.add(is_head, "the tag is on the current commit")
    base = git("rev-parse", args.base)
    checks.add(git("rev-parse", f"{version}^") == base, f"built on {args.base}")
    checks.add(not git("status", "--porcelain"), "nothing left out of the commit")
    marks = version_marks(version, flavors("HEAD"))
    wrong = [path for path, mark in marks.items() if mark not in git_show("HEAD", path)]
    checks.add(
        not wrong, f"{version} in {len(marks) - len(wrong)} files of {len(marks)}"
    )
    for path in wrong:
        print(f"     {path}: {marks[path]} not found")
    hooks = hook_versions(git_show("HEAD", ".pre-commit-hooks.yaml"))
    checks.add(hooks == {version[1:]}, f"native hooks: {', '.join(sorted(hooks))}")
    diff = gh_cli.git(None, "diff", f"{version}^", version)
    private = private_lines(diff, [os.path.expanduser("~"), os.getcwd()])
    checks.add(
        not private,
        "no personal folder nor token" + "".join(f"\n     {x}" for x in private[:5]),
    )
    print("    ", git("diff", "--shortstat", f"{version}^", version))
    return checks.failed


def command_runs(args):
    version = args.version
    if github_release(version) is None:
        sys.exit(f"The GitHub release {version} is not published: nothing is deployed")
    fetch_git("--force", "origin", "tag", version)
    related, missing = release_runs(version)
    unfinished = 0
    for run, jobs in zip(related, in_parallel(run_jobs, related)):
        states = {}
        for state, name in jobs:
            states.setdefault(state, []).append(name)
        unfinished += run["conclusion"] != "success"
        counts = ", ".join(f"{len(names)} {state}" for state, names in states.items())
        print(f"{run['conclusion'] or run['status']:<12}{run['name']}: {counts}")
        if run["status"] == "waiting":
            print(f"            TO APPROVE: {run['html_url']}")
        for name in states.get("failure", []):
            print(f"            FAILED: {name} {run['html_url']}")
    if missing:
        print("Not started yet:", ", ".join(missing))
    ids = {run["id"] for run in related}
    others = [run for run in active_runs() if run["id"] not in ids]
    if others:
        print(
            "\nNot related to the release. Cancel only with the maintainer's agreement:"
        )
    for run in others:
        print(" ", describe_run(run))
    return unfinished + len(missing)


def command_published(args):
    version, number, major = args.version, args.version[1:], major_tag(args.version)
    checks = Checks()
    fetch_git("--tags", "--force", "origin")
    release = gh_cli.api(f"repos/{REPOSITORY}/releases/latest")
    checks.add(
        release["tag_name"] == version and not release["prerelease"],
        f"latest GitHub release: {release['tag_name']}",
    )
    commit = git("rev-parse", f"{version}^{{commit}}")
    for tag in (major, "latest"):
        found = git("rev-parse", f"{tag}^{{commit}}", check=False)
        checks.add(found == commit, f"git tag {tag} on the release commit")

    tags = (version, major, "latest")
    for kind, images in (
        ("main", main_images(version)),
        ("linter", linter_images(version)),
    ):
        digests = in_parallel(lambda name: image_digests(name, tags), images)
        bad = [
            f"{name}: {dict(zip(tags, values))}"
            for name, values in zip(images, digests)
            if None in values or len(set(values)) != 1
        ]
        text = f"{kind} images: {len(images) - len(bad)} of {len(images)} on {', '.join(tags)}"
        checks.add(not bad, text + "".join(f"\n     {line}" for line in bad[:10]))

    npm = fetch_json(
        "https://registry.npmjs.org/-/package/mega-linter-runner/dist-tags"
    )
    checks.add(
        (npm or {}).get("latest") == number, f"npm latest: {(npm or {}).get('latest')}"
    )
    # The page of the latest version can be late by some minutes
    pypi = fetch_json(f"https://pypi.org/pypi/megalinter/{number}/json")
    checks.add(bool(pypi and pypi["urls"]), f"PyPI: megalinter {number}")

    versions = fetch_json(f"{SITE}/versions.json") or []
    names = [{item["version"], *item["aliases"]} for item in versions]
    latest = next(
        (sorted(group - {"latest"}) for group in names if "latest" in group), []
    )
    checks.add(number in latest, f"documentation: latest is {', '.join(latest)}")
    sitemap = fetch(f"{SITE}/latest/sitemap.xml")[2].decode("utf-8")
    pages = re.findall(r"<loc>(.*?)</loc>", sitemap)
    broken = [
        page
        for page, answer in zip(pages, in_parallel(fetch, pages, 16))
        if answer[0] != 200
    ]
    checks.add(
        len(pages) > 100 and not broken,
        f"documentation: {len(pages) - len(broken)} of {len(pages)} pages open"
        + "".join(f"\n     {page}" for page in broken[:10]),
    )
    return checks.failed


def command_smoke(args):
    with open(os.path.join(HERE, "smoke.yml"), encoding="utf-8") as file:
        workflow = file.read().replace("{{VERSION}}", args.version[1:])
    linters = "".join(
        f"  - {key}\n"
        for key in ("PYTHON_RUFF", "MARKDOWN_MARKDOWNLINT", "YAML_YAMLLINT")
    )
    files = {
        ".github/workflows/smoke.yml": workflow,
        ".mega-linter.yml": f"---\nENABLE_LINTERS:\n{linters}NATIVE_LINTERS:\n{linters}",
        "README.md": "# Test\n\nTest of a released MegaLinter version.\n",
        # The unused import (F401) is the error that every job must find
        "src/planted.py": "import os\n\n\ndef add(a, b):\n    return a + b\n",
    }
    for path, content in files.items():
        target = os.path.join(args.folder, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as file:
            file.write(content)
    print(f"{len(files)} files written in {args.folder}")
    return 0


def version_argument(value):
    if not VERSION_RE.match(value):
        raise argparse.ArgumentTypeError("expected vX.Y.Z")
    return value


def main():
    parser = argparse.ArgumentParser(description="Checks of a MegaLinter release")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status").set_defaults(run=command_status)
    beta = commands.add_parser("beta")
    beta.add_argument("--linters", action="store_true", help="standalone images too")
    beta.set_defaults(run=command_beta)
    for name, function in (
        ("notes", command_notes),
        ("commit", command_commit),
        ("runs", command_runs),
        ("published", command_published),
        ("smoke", command_smoke),
    ):
        command = commands.add_parser(name)
        command.add_argument("version", type=version_argument)
        command.set_defaults(run=function)
        if name == "notes":
            command.add_argument(
                "--picks", help='JSON file: {"Theme": [pull requests]}'
            )
            command.add_argument("--out", help="file, outside of the repository")
            command.add_argument("--previous", help="tag of the previous release")
            command.add_argument("--maintainers", help="logins, default: yours")
        elif name == "commit":
            command.add_argument("--base", default="origin/main")
        elif name == "smoke":
            command.add_argument("folder")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(min(args.run(args), 1))


if __name__ == "__main__":
    main()
