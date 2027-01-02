#!/usr/bin/env python3
# Driver of the e2e skill. See SKILL.md
#
#   e2e.py start   creates the test repository of a run
#   e2e.py run     runs the scenarios of a run (all of them, or --only some)
#   e2e.py sync    updates the scripts of the test repository, after a fix in this skill
#   e2e.py report  writes the report and the history line of a run
#   e2e.py close   renames then archives the test repository
#   e2e.py list    lists the runs of this computer
#
# The files of a run (state, clone, results) are in ~/.megalinter-e2e/<run>
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import gh_cli
import registry
import results
from pull_request import PullRequest, common

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPTS_DIR)
CI_DIR = os.path.join(SKILL_DIR, "ci")
HISTORY_FILE = os.path.join(SKILL_DIR, "history", "runs.jsonl")
REPORTS_DIR = os.path.join(SKILL_DIR, "reports")
RUNS_DIR = os.path.join(os.path.expanduser("~"), ".megalinter-e2e")

MEGALINTER_REPO = "oxsecurity/megalinter"
REPOSITORY_PREFIX = "megalinter-e2e-"
ARCHIVED_SUFFIX = "-old-"
SERVICE_PREFIX = "E2E_SERVICE_"
SERVICES_SECRET = "E2E_SERVICES"
JOB_TIMEOUT = 4 * 3600
STALE_IMAGE_DAYS = 14

QUICK = ["images", "install", "pull-request", "features", "native"]
STANDARD = QUICK + [
    "configuration",
    "edge-cases",
    "options",
    "security",
    "merge-requests",
    "reporters",
    "performance",
    "hooks",
    "custom-flavor",
    "flavors",
    "standalone",
    "heavy-repository",
    "local-native",
    "claude-plugin",
]
LEVELS = {"quick": QUICK, "standard": STANDARD, "full": STANDARD}
# Scenarios using the result of another one
DEPENDENCIES = {"pull-request": "install", "reporters": "pull-request"}
# Scenarios running on this computer, one after the other, and their script
LOCAL_SCENARIOS = {"local-native": "native", "claude-plugin": "claude-plugin"}
DRIVER_SCENARIOS = ("images", "pull-request", *LOCAL_SCENARIOS)

LINUX, LINUX_ARM = "ubuntu-latest", "ubuntu-24.04-arm"
MACOS, WINDOWS = "macos-latest", "windows-latest"
MAIN_FLAVORS = ["all", "ci_light", "javascript", "python"]
MAIN_LINTERS = [
    "BASH_SHELLCHECK",
    "DOCKERFILE_HADOLINT",
    "JAVASCRIPT_ES",
    "PYTHON_RUFF",
    "REPOSITORY_TRIVY",
    "YAML_PRETTIER",
]
STANDALONE_SHARDS = 10

PRINT_LOCK = threading.Lock()
LOCAL_LOCK = threading.Lock()


def log(message):
    with PRINT_LOCK:
        print(f"{datetime.now():%H:%M:%S} {message}", flush=True)


# ---- State ----


def run_dir(run):
    return os.path.join(RUNS_DIR, run)


def load_state(run):
    path = os.path.join(run_dir(run), "state.json")
    if not os.path.isfile(path):
        raise SystemExit(f"Unknown run {run}: see e2e.py list")
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def save_state(state):
    path = os.path.join(run_dir(state["run"]), "state.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(state, file, indent=2)


def all_runs():
    names = os.listdir(RUNS_DIR) if os.path.isdir(RUNS_DIR) else []
    return [
        load_state(name)
        for name in sorted(names)
        if os.path.isfile(os.path.join(run_dir(name), "state.json"))
    ]


# ---- Start ----


# A dist-tag of npm (beta, latest) or a version, to an exact version
def resolve_runner(version):
    package = registry.get_json("https://registry.npmjs.org/mega-linter-runner")
    version = version.removeprefix("v")
    resolved = package["dist-tags"].get(version, version)
    if resolved not in package["versions"]:
        raise SystemExit(f"mega-linter-runner {version} is not published on npm")
    return resolved


def select_scenarios(level, names, local):
    scenarios = names or LEVELS[level]
    unknown = sorted(set(scenarios) - set(STANDARD))
    if unknown:
        raise SystemExit(f"Unknown scenarios: {', '.join(unknown)}")
    selected = set(scenarios)
    for scenario in scenarios:
        while scenario in DEPENDENCIES:
            scenario = DEPENDENCIES[scenario]
            selected.add(scenario)
    if not local:
        selected -= set(LOCAL_SCENARIOS)
    return [scenario for scenario in STANDARD if scenario in selected]


def command_start(arguments):
    scenarios = select_scenarios(
        arguments.level, arguments.scenarios, not arguments.no_local
    )
    for tag in (arguments.megalinter, arguments.reference):
        if registry.image_info("megalinter", tag) is None:
            raise SystemExit(f"ghcr.io/oxsecurity/megalinter:{tag} is not published")
    runner = resolve_runner(arguments.runner or arguments.megalinter)
    owner = arguments.owner or gh_cli.gh("api", "user", "--jq", ".login").strip()
    run = f"{datetime.now():%Y%m%d-%H%M}"
    state = {
        "run": run,
        "level": arguments.level,
        "scenarios": scenarios,
        "megalinter": arguments.megalinter,
        "runner": runner,
        "reference": arguments.reference,
        "repository": f"{owner}/{REPOSITORY_PREFIX}{run}",
        "status": "open",
    }
    os.makedirs(run_dir(run))
    save_state(state)
    create_repository(state)
    log(f"Run {run}: https://github.com/{state['repository']}")
    log(f"Scenarios: {', '.join(scenarios)}")
    return run


def copy_scripts(clone):
    shutil.copytree(
        os.path.join(CI_DIR, "e2e"),
        os.path.join(clone, "e2e"),
        ignore=shutil.ignore_patterns("__pycache__"),
        dirs_exist_ok=True,
    )
    workflows = os.path.join(clone, ".github", "workflows")
    os.makedirs(workflows, exist_ok=True)
    shutil.copy(os.path.join(CI_DIR, "e2e-scenario.yml"), workflows)


# In a clone of its own: the pull-request scenario can be using the one of the run
def command_sync(arguments):
    state = load_state(arguments.run)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        url = f"https://github.com/{state['repository']}.git"
        gh_cli.git(folder, "clone", "-q", "--depth", "1", url, ".")
        copy_scripts(folder)
        configure_git(folder)
        gh_cli.git(folder, "add", "e2e", ".github/workflows/e2e-scenario.yml")
        if gh_cli.git(folder, "diff", "--cached", "--name-only").strip():
            gh_cli.git(
                folder, "commit", "-q", "--no-verify", "-m", "Update the scripts"
            )
            gh_cli.git(folder, "push", "-q", "origin", "main")
    log("Scripts of the test repository up to date")


# The repository is public: not the identity of the user
def configure_git(clone):
    gh_cli.git(clone, "config", "user.name", "MegaLinter e2e")
    gh_cli.git(clone, "config", "user.email", "e2e@example.com")
    gh_cli.git(clone, "config", "commit.gpgsign", "false")
    gh_cli.git(clone, "config", "core.autocrlf", "false")


def create_repository(state):
    clone = os.path.join(run_dir(state["run"]), "clone")
    copy_scripts(clone)
    with open(os.path.join(clone, "README.md"), "w", encoding="utf-8") as file:
        file.write(
            f"# MegaLinter e2e {state['run']}\n\n"
            "Throwaway repository of the end to end tests of "
            f"[MegaLinter](https://github.com/{MEGALINTER_REPO}). "
            "Its sources have planted problems.\n"
        )
    gh_cli.git(clone, "init", "-q", "-b", "main")
    configure_git(clone)
    gh_cli.git(clone, "add", ".")
    gh_cli.git(clone, "commit", "-q", "--no-verify", "-m", "MegaLinter e2e scenarios")
    gh_cli.gh(
        *["repo", "create", state["repository"], "--public", "--disable-wiki"],
        *["--description", "Throwaway repository of the MegaLinter e2e tests"],
    )
    url = f"https://github.com/{state['repository']}.git"
    gh_cli.git(clone, "remote", "add", "origin", url)
    gh_cli.git(clone, "push", "-q", "-u", "origin", "main")
    services = user_services()
    if services:
        gh_cli.gh(
            *["secret", "set", SERVICES_SECRET, "-R", state["repository"]],
            input_text=json.dumps(services),
        )
        log(f"Real services: {', '.join(sorted(services))}")


# E2E_SERVICE_JIRA_URL=... in the .env file of the main checkout gives JIRA_URL to MegaLinter
def user_services():
    common_dir = gh_cli.git(
        SKILL_DIR, "rev-parse", "--path-format=absolute", "--git-common-dir"
    ).strip()
    path = os.path.join(os.path.dirname(common_dir), ".env")
    if not os.path.isfile(path):
        return {}
    services = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            name, separator, value = line.strip().partition("=")
            value = value.strip().strip("\"'")
            if separator and value and name.startswith(SERVICE_PREFIX):
                services[name.removeprefix(SERVICE_PREFIX)] = value
    return services


# ---- Jobs of the scenarios running in GitHub Actions ----


def job(name, os_name=LINUX, free_disk=False, **args):
    return {"name": name, "os": os_name, "free_disk": free_disk, "args": args}


def folders_of(path, version):
    ref = common.SOURCE_REFS.get(version, version)
    items = gh_cli.api(f"repos/{MEGALINTER_REPO}/contents/{path}?ref={ref}")
    return sorted(item["name"] for item in items if item["type"] == "dir")


def flavors_of(version):
    return ["all"] + [
        name for name in folders_of("flavors", version) if name != "custom-builder"
    ]


def shards(items, count):
    return [items[index::count] for index in range(count) if items[index::count]]


def build_jobs(scenario, state):
    level = state["level"]
    if scenario == "native":
        platforms = {"linux": LINUX, "windows": WINDOWS}
        if level != "quick":
            platforms |= {"linux-arm": LINUX_ARM, "macos": MACOS}
        return [job(f"native-{name}", system) for name, system in platforms.items()]
    if scenario in ("edge-cases", "options"):
        prefix = scenario.split("-")[0]
        platforms = {"linux": LINUX, "windows": WINDOWS, "macos": MACOS}
        return [job(f"{prefix}-docker", mode="docker")] + [
            job(f"{prefix}-native-{name}", system, mode="native")
            for name, system in platforms.items()
        ]
    if scenario == "security":
        platforms = {"linux": LINUX, "windows": WINDOWS, "macos": MACOS}
        return [job("security-docker", free_disk=True, mode="docker")] + [
            job(f"security-native-{name}", system, mode="native")
            for name, system in platforms.items()
        ]
    if scenario == "hooks":
        return [job("hooks-linux"), job("hooks-windows", WINDOWS)]
    if scenario == "flavors":
        flavors = flavors_of(state["megalinter"]) if level == "full" else MAIN_FLAVORS
        return [job(f"flavor-{name}", free_disk=True, flavor=name) for name in flavors]
    if scenario == "standalone":
        if level != "full":
            return [job("standalone", free_disk=True, linters=MAIN_LINTERS)]
        linters = [name.upper() for name in folders_of("linters", state["megalinter"])]
        return [
            job(f"standalone-{index + 1}", free_disk=True, linters=shard)
            for index, shard in enumerate(shards(linters, STANDALONE_SHARDS))
        ]
    if scenario == "heavy-repository":
        jobs = [
            job("heavy-docker", free_disk=True, cases=["core", "changed"]),
            job("heavy-native-linux", cases=["native"]),
            job("heavy-native-windows", WINDOWS, cases=["native"]),
            job("heavy-full", free_disk=True, cases=["full"], flavor="all"),
        ]
        return jobs if level == "full" else jobs[:-1]
    if scenario == "reporters":
        return [job("reporters", pull_request=state.get("pull_request"))]
    return [job(scenario, free_disk=scenario in ("performance", "custom-flavor"))]


def run_in_actions(scenario, state, output_dir):
    repository = state["repository"]
    jobs = build_jobs(scenario, state)
    token = uuid.uuid4().hex[:12]
    fields = {
        "scenario": scenario,
        "token": token,
        "jobs": json.dumps(jobs),
        "megalinter": state["megalinter"],
        "runner": state["runner"],
        "reference": state["reference"],
    }
    options = [
        item for key, value in fields.items() for item in ("-f", f"{key}={value}")
    ]
    command = ["workflow", "run", "e2e-scenario.yml", "-R", repository, "--ref", "main"]
    for attempt in range(6):
        try:
            gh_cli.gh(*command, *options)
            break
        except RuntimeError:
            # A workflow pushed a moment ago can be unknown for a while
            if attempt == 5:
                raise
            threading.Event().wait(10)
    run = gh_cli.wait_run(
        repository,
        "&event=workflow_dispatch",
        lambda item: token in item["display_title"],
        JOB_TIMEOUT,
    )
    if run is None or run["status"] != "completed":
        raise RuntimeError(f"No completed workflow run for {scenario}")
    log(f"{scenario}: {run['conclusion']} {run['html_url']}")
    gh_cli.download_artifacts(repository, run["id"], output_dir)
    missing = [
        item["name"]
        for item in jobs
        if not os.path.isfile(
            os.path.join(output_dir, f"e2e-{item['name']}", "results.json")
        )
    ]
    if missing:
        raise RuntimeError(f"No result from {', '.join(missing)}: {run['html_url']}")
    path = f"repos/{repository}/actions/runs/{run['id']}/jobs?per_page=100"
    succeeded = {
        item["name"]
        for item in gh_cli.api(path)["jobs"]
        if item["conclusion"] == "success"
    }
    stopped = [
        item["name"]
        for item in jobs
        if item["name"] not in succeeded
        and not has_failure(os.path.join(output_dir, f"e2e-{item['name']}"))
    ]
    if stopped:
        raise RuntimeError(
            f"Stopped before the end: {', '.join(stopped)}: {run['html_url']}"
        )


# The results are saved after each check: without a failure in them, a job that did not succeed
# was stopped (time limit, lost runner), and its last checks are missing
def has_failure(folder):
    with open(os.path.join(folder, "results.json"), encoding="utf-8") as file:
        return len(results.failures([json.load(file)])) > 0


# ---- Scenarios running in the driver ----


def write_results(output_dir, scenario, checks, metrics):
    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "results.json"), "w", encoding="utf-8") as file:
        json.dump(
            {
                "scenario": scenario,
                "job": scenario,
                "checks": checks,
                "metrics": metrics,
            },
            file,
            indent=2,
        )


# The images of the disabled linters stay in the registry, but no release rebuilds them
def is_abandoned(image, main_image):
    ages = [info and info["age_days"] for info in (image, main_image)]
    return None not in ages and ages[0] > ages[1] + STALE_IMAGE_DAYS


def run_images(state, output_dir):
    megalinter, reference = state["megalinter"], state["reference"]
    names = {
        "megalinter" if flavor == "all" else f"megalinter-{flavor}"
        for flavor in flavors_of(megalinter)
    }
    names.add("megalinter-custom-flavor-builder")
    if state["level"] != "quick":
        names |= {
            f"megalinter-only-{name}" for name in folders_of("linters", megalinter)
        }
    infos = registry.images_info(sorted(names), [megalinter, reference])
    metrics, missing, new, abandoned = {}, [], [], []
    stale, old_linters, unreleased = [], [], []
    for name in sorted(names):
        candidate, old = infos[(name, megalinter)], infos[(name, reference)]
        # A flavor is never abandoned: an old image means that its release failed
        if "-only-" in name and is_abandoned(old, infos[("megalinter", reference)]):
            abandoned.append(name)
            continue
        if candidate is None:
            # Unknown to the reference too: a linter added since the last release
            (unreleased if old is None and "-only-" in name else missing).append(name)
            continue
        metrics[name] = {"value": round(candidate["mb"], 1), "unit": "MB"}
        if old is None:
            new.append(name)
        else:
            metrics[name]["reference"] = round(old["mb"], 1)
        age = candidate["age_days"]
        if megalinter == "beta" and age is not None and age > STALE_IMAGE_DAYS:
            (old_linters if "-only-" in name else stale).append(f"{name} ({age} days)")

    def check(check_id, problems, status, detail):
        return {
            "id": check_id,
            "status": status if problems else results.OK,
            "detail": f"{detail}: {problems or 'none'}",
        }

    checks = [
        check(
            "IMAGES-PUBLISHED", missing, results.FAIL, f"{len(names)} images, missing"
        ),
        check(
            "IMAGES-NEW-LINTERS",
            unreleased,
            results.WARN,
            "new linters without image yet, --linter can not run them",
        ),
        check("IMAGES-RECENT", stale, results.WARN, "beta images not rebuilt recently"),
        # The repository variable BETA_LINTERS_ENABLED turns their beta builds off
        check(
            "IMAGES-LINTERS-RECENT",
            old_linters[:3],
            results.SKIP,
            f"{len(old_linters)} linter images not rebuilt since the last release, examples",
        ),
        check(
            "IMAGES-ABANDONED",
            [],
            results.OK,
            f"ignored, of disabled linters: {abandoned or 'none'}, other",
        ),
        check(
            "IMAGES-NEW", [], results.OK, f"not in {reference}: {new or 'none'}, other"
        ),
    ]
    write_results(output_dir, "images", checks, metrics)


def latest_attempt(state, scenario):
    folder = os.path.join(run_dir(state["run"]), "results", scenario)
    numbers = (
        [int(name) for name in os.listdir(folder)] if os.path.isdir(folder) else []
    )
    return os.path.join(folder, str(max(numbers))) if numbers else None


def run_pull_request(state, output_dir):
    if state.get("pull_request"):
        raise RuntimeError(
            "The pull request of this run already exists: start a new run with "
            "--scenarios pull-request"
        )
    clone = os.path.join(run_dir(state["run"]), "clone")
    install_dir = os.path.join(latest_attempt(state, "install"), "e2e-install")
    try:
        PullRequest(state, clone, install_dir, output_dir).run()
    finally:
        # Its number, even after an error: the reporters scenario needs it
        save_state(state)


# On this computer, in a temporary folder. Docker is never used
def run_local(scenario, state, output_dir):
    environment = dict(
        os.environ,
        PYTHONUTF8="1",
        # An antivirus or a proxy can inspect the HTTPS connections of this computer
        UV_NATIVE_TLS="1",
        NODE_USE_SYSTEM_CA="1",
        E2E_JOB=scenario,
        E2E_MEGALINTER=state["megalinter"],
        E2E_RUNNER=state["runner"],
        E2E_REFERENCE=state["reference"],
    )
    script = os.path.join(CI_DIR, "e2e", "run.py")
    os.makedirs(output_dir, exist_ok=True)
    with open(
        os.path.join(output_dir, "console.log"), "w", encoding="utf-8"
    ) as console:
        process = subprocess.run(
            [sys.executable, "-B", script, LOCAL_SCENARIOS[scenario]]
            + ["--output", output_dir],
            env=environment,
            stdout=console,
            stderr=subprocess.STDOUT,
            check=False,
        )
    if not os.path.isfile(os.path.join(output_dir, "results.json")):
        raise RuntimeError(f"No result from {scenario}: see {output_dir}")
    if process.returncode != 0 and not has_failure(output_dir):
        raise RuntimeError(f"{scenario} stopped before the end: see {output_dir}")


def run_scenario(scenario, state, done):
    dependency = DEPENDENCIES.get(scenario)
    if dependency in done:
        done[dependency].wait()
    folder = os.path.join(run_dir(state["run"]), "results", scenario)
    os.makedirs(folder, exist_ok=True)
    output_dir = os.path.join(folder, str(len(os.listdir(folder)) + 1))
    os.makedirs(output_dir)
    log(f"{scenario}: started")
    try:
        if dependency and latest_attempt(state, dependency) is None:
            raise RuntimeError(f"Run the {dependency} scenario first")
        if scenario == "reporters" and not state.get("pull_request"):
            raise RuntimeError("No pull request: the pull-request scenario failed")
        if scenario == "images":
            run_images(state, output_dir)
        elif scenario == "pull-request":
            run_pull_request(state, output_dir)
        elif scenario in LOCAL_SCENARIOS:
            with LOCAL_LOCK:
                run_local(scenario, state, output_dir)
        else:
            run_in_actions(scenario, state, output_dir)
    except Exception as error:
        log(f"{scenario}: {error}")
        checks = [
            {
                "id": "SCENARIO-ERROR",
                "status": results.FAIL,
                "detail": " ".join(traceback.format_exc()[-600:].split()),
            }
        ]
        write_results(os.path.join(output_dir, "driver"), scenario, checks, {})
    finally:
        done[scenario].set()
    summarize(scenario, state)


def summarize(scenario, state):
    attempts = results.collect(run_dir(state["run"]), [scenario])
    findings, measures, counts = results.analyze(
        attempts, results.read_history(HISTORY_FILE), state["megalinter"]
    )
    text = ", ".join(f"{count} {status}" for status, count in counts[scenario].items())
    log(f"{scenario}: {text}")
    for item in findings:
        if item["status"] in (results.FAIL, results.WARN):
            log(
                f"  [{item['status']}] {item['job']} {item['id']}: {item['detail'][:300]}"
            )
    for item in measures:
        if item["status"] != results.OK:
            reference = item.get("reference")
            log(
                f"  [{item['status']}] {item['name']}: {item['value']} (reference {reference}, past {item['past']})"
            )


def command_run(arguments):
    state = load_state(arguments.run)
    if state["status"] != "open":
        raise SystemExit(f"The repository of the run {arguments.run} is archived")
    selected = arguments.only or state["scenarios"]
    unknown = sorted(set(selected) - set(STANDARD))
    if unknown:
        raise SystemExit(f"Unknown scenarios: {', '.join(unknown)}")
    state["scenarios"] = [
        name for name in STANDARD if name in {*state["scenarios"], *selected}
    ]
    # It can not be replayed: a new attempt would only replace its result with a failure
    if state.get("pull_request") and "pull-request" in selected:
        log("pull-request: already done, start a new run to test it again")
        selected = [name for name in selected if name != "pull-request"]
        if not selected:
            return
    # The result of a previous report is outdated: the close command needs a new one
    state.pop("result", None)
    save_state(state)
    done = {scenario: threading.Event() for scenario in selected}
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        list(pool.map(lambda scenario: run_scenario(scenario, state, done), selected))


# ---- Report ----


def command_report(arguments):
    state = load_state(arguments.run)
    collected = results.collect(run_dir(state["run"]), state["scenarios"])
    history = [
        run for run in results.read_history(HISTORY_FILE) if run["run"] < state["run"]
    ]
    findings, measures, counts = results.analyze(
        collected, history, state["megalinter"]
    )
    report = results.build_report(state, findings, measures, counts)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    path = os.path.join(REPORTS_DIR, f"{state['run']}-{state['megalinter']}.md")
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(report)
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    results.save_history(HISTORY_FILE, results.history_entry(state, measures, counts))
    state["result"] = results.worst_status(counts)
    save_state(state)
    log(f"{state['result']}: {path}")


# ---- Close ----


# Only the repositories created by this driver: never another one of the account. The name is
# kept when a previous close renamed the repository, then failed to archive it
def archived_name(repository, today):
    name = repository.split("/")[1]
    created = re.escape(REPOSITORY_PREFIX) + r"\d{8}-\d{4}"
    if re.fullmatch(created + re.escape(ARCHIVED_SUFFIX) + r"\d{4}", name):
        return name
    if not re.fullmatch(created, name):
        raise SystemExit(f"{repository} is not a test repository of this skill")
    return f"{name}{ARCHIVED_SUFFIX}{today:%m%d}"


def command_close(arguments):
    state = load_state(arguments.run)
    if state["status"] != "open":
        raise SystemExit(f"The run {arguments.run} is already closed")
    if state.get("result") in (None, results.FAIL) and not arguments.force:
        raise SystemExit(
            "This run failed or has no report: its repository is kept for its issues. "
            "Use --force once they are fixed"
        )
    repository = state["repository"]
    new_name = archived_name(repository, datetime.now())
    # Before the archive, that makes everything read-only
    secrets = gh_cli.api(f"repos/{repository}/actions/secrets")["secrets"]
    for secret in secrets:
        gh_cli.gh("secret", "delete", secret["name"], "-R", repository)
    if new_name != repository.split("/")[1]:
        gh_cli.gh("repo", "rename", new_name, "-R", repository, "--yes")
        state["repository"] = f"{repository.split('/')[0]}/{new_name}"
        save_state(state)
    gh_cli.gh("repo", "archive", state["repository"], "--yes")
    state["status"] = "archived"
    save_state(state)
    log(f"Renamed and archived: https://github.com/{state['repository']}")


def command_list(_arguments):
    for state in all_runs():
        print(
            f"{state['run']}  {state['status']:8}  {state.get('result', '-'):5}  "
            f"{state['level']:8}  {state['megalinter']} vs {state['reference']}  "
            f"https://github.com/{state['repository']}"
        )


def names_list(text):
    return [name.strip() for name in text.split(",") if name.strip()]


def parse_arguments():
    parser = argparse.ArgumentParser(description="End to end tests of MegaLinter")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="Create the test repository of a run")
    start.add_argument("--level", choices=list(LEVELS), default="standard")
    start.add_argument("--scenarios", type=names_list, help="Names, instead of a level")
    start.add_argument("--megalinter", default="beta", help="Tested version")
    start.add_argument("--runner", help="mega-linter-runner version (default: same)")
    start.add_argument("--reference", default="latest", help="Version to compare with")
    start.add_argument("--owner", help="GitHub account (default: the connected one)")
    start.add_argument(
        "--no-local", action="store_true", help="Install nothing on this computer"
    )
    run = commands.add_parser("run", help="Run the scenarios of a run")
    run.add_argument("run")
    run.add_argument("--only", type=names_list, help="Run (again) these scenarios")
    sync = commands.add_parser("sync", help="Update the scripts of the test repository")
    sync.add_argument("run")
    report = commands.add_parser("report", help="Write the report of a run")
    report.add_argument("run")
    close = commands.add_parser("close", help="Rename and archive the test repository")
    close.add_argument("run")
    close.add_argument("--force", action="store_true", help="Even after a failure")
    commands.add_parser("list", help="List the runs of this computer")
    return parser.parse_args()


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = parse_arguments()
    {
        "start": command_start,
        "run": command_run,
        "sync": command_sync,
        "report": command_report,
        "close": command_close,
        "list": command_list,
    }[arguments.command](arguments)


if __name__ == "__main__":
    main()
