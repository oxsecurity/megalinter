# The MegaLinter plugin of Claude Code, on the computer of the user: installed from its public
# marketplace, then used by real sessions on small projects, in native mode only.
# The agent has no access to a container engine, to GitHub, nor to the tokens of the environment
import json
import os
import re
import shutil
import sys

from common import (
    FAIL,
    HIDDEN_ENV_PREFIXES,
    SKIP,
    WARN,
    read_file,
    read_report,
)
from demo import DEMO_FILES, FILE_LINTERS, config, yaml_list
from native_mode import Native

PLUGIN = "megalinter@megalinter"
MARKETPLACE = "oxsecurity/megalinter"
SKILLS = ["megalinter", "megalinter-check", "megalinter-fix", "megalinter-setup"]
AGENTS = ["megalinter-fixer", "megalinter-runner", "megalinter-watcher"]
MODEL = "sonnet"
SESSION_TIMEOUT = 2400
# Stops a session that loops
SESSION_BUDGET_USD = 5
# Every problem has one obvious fix: the agent has nobody to ask
PROJECT_FILES = dict(
    DEMO_FILES,
    **{
        "config/settings.yml": "---\nserver:\n    host: localhost   \n    port: 8080\n",
        "src/totals.py": "def total(values):\n    return sum(value)\n",
    },
)
NATIVE_CONFIG = config(yaml_list("NATIVE_LINTERS", FILE_LINTERS))
ALLOWED_TOOLS = "Bash Read Edit Write Glob Grep Skill Task Agent"
DENIED_TOOLS = [
    *["PowerShell", "WebSearch", "RemoteTrigger", "CronCreate", "PushNotification"],
    *["SendMessage", "SavePlugin", "Bash(docker:*)", "Bash(podman:*)"],
    *["Bash(gh:*)", "Bash(git push:*)", "Bash(claude:*)"],
]
BYPASS_REGEX = r"noqa|(shellcheck|yamllint|markdownlint)[ -]disable|fmt: *(off|skip)"
SENSITIVE_REGEX = r"(?i)token|secret|passw|api_?key|credential"


# Signed in once by the user: the profile and the sessions of the user are never used
def profile_dir():
    default = os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"),
        "megalinter-e2e-claude",
    )
    return os.environ.get("E2E_CLAUDE_PROFILE") or default


class Session:
    def __init__(self, result):
        self.seconds = result.seconds
        self.events = []
        for line in result.log.splitlines():
            if line.startswith("{"):
                try:
                    self.events.append(json.loads(line))
                except ValueError:
                    pass
        self.start = self.event("system", "init")
        self.end = self.event("result")
        self.answer = str(self.end.get("result") or "")
        self.tools = [
            block
            for event in self.events
            if event.get("type") == "assistant"
            for block in event["message"]["content"]
            if block.get("type") == "tool_use"
        ]
        self.skills = [
            str(tool["input"].get("skill")).split(":")[-1]
            for tool in self.tools
            if tool["name"] == "Skill"
        ]
        self.commands = [
            str(tool["input"].get("command"))
            for tool in self.tools
            if tool["name"] == "Bash"
        ]
        cost = self.end.get("total_cost_usd") or 0
        self.summary = (
            f"{self.end.get('subtype') or result.excerpt(lines=2)}, "
            f"{self.end.get('num_turns')} turns, ${cost:.2f}, {self.seconds:.0f} s, "
            f"skills: {self.skills}"
        )

    def event(self, kind, subtype=None):
        for event in self.events:
            if event.get("type") == kind and subtype in (None, event.get("subtype")):
                return event
        return {}


# As written in the shell of the agent: Git Bash on Windows
def runner_folder(context):
    entry = context.install_runner()[1]
    folder = os.path.abspath(os.path.join(entry, "..", "..", "..", ".bin"))
    if sys.platform != "win32":
        return folder
    drive, path = os.path.splitdrive(folder)
    return f"/{drive[0].lower()}{path}".replace("\\", "/")


class Agent:
    def __init__(self, context, plugin_dir):
        self.context = context
        self.plugin_dir = plugin_dir
        self.native = Native(context)
        empty = os.path.join(context.work_dir, "empty")
        os.makedirs(empty, exist_ok=True)
        git_config = os.path.join(empty, "gitconfig")
        with open(git_config, "w", encoding="utf-8") as file:
            file.write("[user]\n\tname = MegaLinter e2e\n\temail = e2e@example.com\n")
        # Read before each command of the agent: the tested runner comes before the one
        # installed on this computer, that the profile of the shell puts in the PATH
        shell_env = os.path.join(empty, "env.sh")
        with open(shell_env, "w", encoding="utf-8", newline="\n") as file:
            file.write(f'export PATH="{runner_folder(context)}:$PATH"\n')
        self.env = {
            name: ""
            for name in os.environ
            if re.search(SENSITIVE_REGEX, name)
            and not name.startswith(HIDDEN_ENV_PREFIXES)
        }
        self.env |= {
            **self.native.env,
            "CLAUDE_CONFIG_DIR": profile_dir(),
            "CLAUDE_ENV_FILE": shell_env,
            # No engine answers there: the rules on the commands are not enough
            "DOCKER_HOST": "tcp://127.0.0.1:1",
            "CONTAINER_HOST": "tcp://127.0.0.1:1",
            "GH_CONFIG_DIR": empty,
            "GH_TOKEN": "none",
            "GIT_CONFIG_GLOBAL": git_config,
            "GIT_TERMINAL_PROMPT": "0",
        }

    def ask(self, name, folder, prompt):
        # A refused command stops some sessions: say it, as the user of this computer would
        prompt += " Docker is not available on this computer, do not try to use it."
        command = [shutil.which("claude"), "-p", prompt, "--model", MODEL]
        command += ["--plugin-dir", self.plugin_dir, "--setting-sources", "project"]
        command += ["--strict-mcp-config", "--no-session-persistence"]
        command += ["--output-format", "stream-json", "--verbose"]
        command += ["--max-budget-usd", str(SESSION_BUDGET_USD)]
        command += ["--allowedTools", ALLOWED_TOOLS]
        command += ["--disallowedTools", *DENIED_TOOLS]
        result = self.context.run(
            name, command, cwd=folder, env=self.env, timeout=SESSION_TIMEOUT
        )
        session = Session(result)
        self.context.metric(name, session.seconds, "s")
        self.context.check(
            f"{name.upper()}-SESSION",
            result.code == 0 and session.end.get("subtype") == "success",
            session.summary,
        )
        return session

    def used(self, name, session, skills, otherwise=FAIL):
        self.context.check(
            f"{name.upper()}-SKILLS",
            set(skills) <= set(session.skills),
            f"expected {skills}, used {session.skills}",
            otherwise,
        )


def run(context):
    plugin_dir = install(context)
    if plugin_dir is None:
        return
    status = context.run(
        "auth-status",
        ["claude", "auth", "status"],
        env={"CLAUDE_CONFIG_DIR": profile_dir()},
    )
    if not re.search(r'"loggedIn": *true', status.log):
        context.record(
            "PLUGIN-SESSIONS",
            SKIP,
            "the test profile is not signed in: run claude auth login with "
            "CLAUDE_CONFIG_DIR set to the megalinter-e2e-claude folder",
        )
        return
    agent = Agent(context, plugin_dir)
    for case in (setup, check, fix):
        try:
            case(context, agent)
        except Exception as error:
            context.record(f"{case.__name__.upper()}-ERROR", FAIL, repr(error))


# In an empty profile: no account is needed, and the one of the user is not changed
def install(context):
    env = {"CLAUDE_CONFIG_DIR": os.path.join(context.work_dir, "claude-install")}
    version = context.run("claude-version", ["claude", "--version"], env=env)
    if version.code != 0:
        context.record("PLUGIN-INSTALL", SKIP, "Claude Code is not installed")
        return None
    for name, args in (
        ("marketplace", ["marketplace", "add", MARKETPLACE]),
        ("plugin-install", ["install", PLUGIN]),
        ("plugin-list", ["list", "--json"]),
    ):
        result = context.run(name, ["claude", "plugin", *args], env=env)
        if result.code != 0:
            context.record("PLUGIN-INSTALL", FAIL, result.excerpt())
            return None
    listing = re.search(r"^\[.*^\]", result.log, re.DOTALL | re.MULTILINE)
    plugins = json.loads(listing.group()) if listing else []
    found = [plugin for plugin in plugins if plugin["id"] == PLUGIN]
    installed = found[0] if found else {}
    context.check(
        "PLUGIN-INSTALL",
        installed.get("enabled") and os.path.isdir(installed.get("installPath", "")),
        f"version {installed.get('version')}, Claude Code {version.excerpt(lines=1)}",
    )
    return installed.get("installPath")


def setup(context, agent):
    folder = context.workspace("setup", PROJECT_FILES)
    session = agent.ask(
        "setup",
        folder,
        "Set MegaLinter up on my repo, in native mode only: no CI, no git "
        "hooks. Take the recommended linters, I can not answer questions.",
    )
    loaded = [name.split(":")[-1] for name in session.start.get("skills", [])]
    agents = [name.split(":")[-1] for name in session.start.get("agents", [])]
    missing = sorted({*SKILLS, *AGENTS} - {*loaded, *agents})
    context.check("PLUGIN-COMPONENTS", not missing, f"missing: {missing}")
    agent.used("setup", session, ["megalinter-setup"])
    written = read_file(folder, ".mega-linter.yml")
    context.check(
        "SETUP-CONFIG",
        "NATIVE_LINTERS" in written and "PYTHON_" in written,
        "NATIVE_LINTERS in .mega-linter.yml, with Python linters",
    )
    context.check(
        "SETUP-RUNNER",
        any("mega-linter-runner" in command for command in session.commands),
        "configuration generated by mega-linter-runner, not written by hand",
        WARN,
    )
    context.check(
        "SETUP-SCOPE",
        not os.path.isdir(os.path.join(folder, ".github"))
        and not os.path.isfile(os.path.join(folder, ".git", "hooks", "pre-commit")),
        "no CI file and no git hook added",
    )


def check(context, agent):
    folder = context.workspace("check", PROJECT_FILES, NATIVE_CONFIG)
    session = agent.ask(
        "check",
        folder,
        "Which MegaLinter errors does my repo have? Do not change any file.",
    )
    agent.used("check", session, ["megalinter-check"])
    changes = context.git(folder, "status", "--porcelain").split("\n")
    context.check("CHECK-READ-ONLY", changes == [""], f"changed files: {changes}")
    missing = [
        text for text in ("totals.py", "deploy.sh") if text not in session.answer
    ]
    context.check("CHECK-ANSWER", not missing, f"not in the answer: {missing}")


def fix(context, agent):
    folder = context.workspace("fix", PROJECT_FILES, NATIVE_CONFIG)
    session = agent.ask("fix", folder, "Run MegaLinter on my repo and fix the errors.")
    agent.used("fix", session, ["megalinter-check"])
    # The result counts: simple errors are sometimes fixed without the guides of this skill
    agent.used("fix-guides", session, ["megalinter-fix"], WARN)
    agent.used("fix-entry", session, ["megalinter"], WARN)
    # Not the word of the agent: MegaLinter is run again
    result = agent.native.run("fix-verify", folder, "--native")
    _report, linters = read_report(folder)
    status = {name: linter.get("status") for name, linter in linters.items()}
    # The agent may leave the problems that do not block, the formatting ones for example
    context.check(
        "FIX-RESULT",
        result.code == 0
        and sorted(linters) == FILE_LINTERS
        and "error" not in status.values(),
        f"exit code {result.code}, {status}",
    )
    bypassed = [
        name
        for name in PROJECT_FILES
        if re.search(BYPASS_REGEX, read_file(folder, name))
    ]
    unchanged = read_file(folder, ".mega-linter.yml") == NATIVE_CONFIG
    context.check(
        "FIX-NO-BYPASS",
        not bypassed and unchanged,
        f"rules disabled in {bypassed}, configuration unchanged: {unchanged}",
    )
    kept = "def total(" in read_file(folder, "src/totals.py")
    kept = kept and "cp build/" in read_file(folder, "scripts/deploy.sh")
    context.check(
        "FIX-KEEPS-CODE", kept, "the function and the command are still there"
    )
