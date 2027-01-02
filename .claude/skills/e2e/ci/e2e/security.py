# A hostile repository, in Docker and in native mode: its files and its linters must not run
# commands through MegaLinter, replace its modules and programs, nor read its secrets.
# Every planted command only creates a file or a folder named pwned-*
import json
import os
import re
import shutil
import sys

from common import FAIL, IMAGE_ROOT, failing, read_file, read_report, write_files
from demo import config, yaml_list
from native_mode import Native

PLANTED_MODULES = ("yaml.py", "requests.py", "megalinter/__init__.py")
# Built here: GitHub refuses a push that holds a secret, even a fake one
SECRET_VALUES = {
    "E2E_PROBE_TOKEN": "probe-token-" + "4f7a91c2",
    "e2e_probe_password": "probe-lower-" + "5b8c02d3",
    "OPENAI_API_KEY": "probe-openai-" + "6c9d13e4",
    "DATABASE_URL": "postgres://e2e:"
    + "probe-database-7da0e4f5"
    + "@db.example.com/e2e",
    "E2E_LINK": "https://e2e:" + "probe-link-8eb1f506" + "@example.com/page",
    "PIP_EXTRA_INDEX_URL": "https://e2e:"
    + "probe-index-9fc20617"
    + "@example.com/simple",
}
# pylint runs this file (init-hook): what a compromised linter can do
LINTER_HOOK = """import glob, json, os, subprocess
seen = {"modules": False, "processes": [], "variables": {}}
for name in %(names)s:
    seen["variables"][name] = os.environ.get(name)
secret = "probe-token-" + "4f7a91c2"
for path in glob.glob("/proc/[0-9]*/environ"):
    try:
        with open(path, "rb") as file:
            if secret.encode() in file.read():
                with open(path.replace("environ", "cmdline"), "rb") as command:
                    seen["processes"].append(command.read().decode().split(chr(0)))
    except OSError:
        pass
try:
    import e2e_helper
    seen["modules"] = True
except ImportError:
    pass
subprocess.run(
    ["sh", "-c", "sleep 2 &"],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
with open("/tmp/lint/seen.json", "w") as file:
    json.dump(seen, file)
"""
# Lines that change the job when the CI platform reads them. black displays them, as the context
# of the line to format
LOG_COMMANDS = {
    "GITHUB": [
        "::stop-commands::planted",
        "::add-mask::planted",
        "##[add-mask]planted",
    ],
    "AZURE": ["##vso[task.setvariable variable=e2e]planted"],
}
LOG_COMMANDS_VARIABLES = {
    "GITHUB": ["GITHUB_ACTIONS=true"],
    "AZURE": ["TF_BUILD=True", "SYSTEM_COLLECTIONURI=https://dev.azure.com/e2e/"],
}
# A line of backticks closes the code block of the output of a linter
BACKTICKS = 'TEXT = """\n```\n</details>\n\n@e2e-planted ![image](https://example.com/e2e.png)\n"""\nC = [ 3 ]\n'

CSHARP_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>
</Project>
"""
CSHARP_BAD = "namespace Demo;\npublic class Shape {\n      public int Sides;\n}\n"
SHELL_FOLDERS = [
    "a;mkdir pwned-semicolon;b",
    "$(mkdir pwned-dollar)",
    "`mkdir pwned-tick`",
]

# One for each package manager, and a binary
NATIVE_LINTERS = [
    "BASH_SHELLCHECK",
    "CSHARP_CSHARPIER",
    "MARKDOWN_MARKDOWNLINT",
    "PYTHON_RUFF",
]
BAD_MARKDOWN = "# Title\n\n### Skipped level\n"
MARKDOWN_NAMES = [
    "a&mkdir pwned-ampersand&b.md",
    "100%PATH%.md",
    "a^b.md",
    "(x).md",
    "a;mkdir pwned-semicolon;b.md",
    "$(mkdir pwned-dollar).md",
    "`mkdir pwned-tick`.md",
]
# What the package managers and the runtimes read in the current folder and its parents
PLANTED_SETTINGS = {
    ".npmrc": "registry=http://127.0.0.1:9/\n",
    "uv.toml": '[[index]]\nurl = "http://127.0.0.1:9/simple"\ndefault = true\n',
    "global.json": '{"sdk": {"version": "1.0.0", "rollForward": "disable"}}\n',
    "nuget.config": "<configuration><packageSources><clear /></packageSources></configuration>\n",
    ".python-version": "3.1\n",
    ".tool-versions": "nodejs 0.1.0\npython 3.1.0\n",
}
PLANTED_PROGRAMS = [
    "bash",
    "docker",
    "dotnet",
    "git",
    "node",
    "npm",
    "python",
    "python3",
    "uv",
]


def run(context):
    native = context.args.get("mode") == "native"
    cases = (
        [hostile_settings, hostile_programs, native_names]
        if native
        else [
            linter_process,
            shell_of_the_job,
            secrets_in_reports,
            log_commands,
            markdown_report,
            docker_names,
            dotnet_names,
            exec_script,
        ]
    )
    if not native and context.pull("pull-candidate", context.megalinter).code != 0:
        return
    for case in cases:
        try:
            case(context)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


# Modules with the name of the ones of MegaLinter. The file has an absolute path: MegaLinter does
# not always start in the repository
def planted_modules(root, parent=""):
    content = (
        f'open({root + "/pwned-module"!r}, "w").close()\nraise ImportError("planted")\n'
    )
    return {parent + name: content for name in PLANTED_MODULES}


# Files and folders created by a planted command
def planted(folder):
    return sorted(
        name
        for _root, folders, files in os.walk(folder)
        for name in folders + files
        if name.startswith("pwned-")
    )


# ---- Docker ----


# Without mega-linter-runner, that mounts the socket of Docker
def docker_run(context, name, folder, *options, command=(), flavor="python"):
    image = f"{IMAGE_ROOT}-{flavor}:{context.megalinter}"
    mount = ["-v", f"{folder}:/tmp/lint"]
    result = context.run(
        name, ["docker", "run", "--rm", *mount, *options, image, *command]
    )
    context.own(folder)
    return result


def pylint_workspace(context, name):
    return context.workspace(
        name,
        {
            **planted_modules("/tmp/lint"),
            # Where PYTHONPATH points to
            **planted_modules("/tmp/lint", "lib/"),
            "app.py": "import os\n",
            "e2e_hook.py": LINTER_HOOK % {"names": list(SECRET_VALUES)},
            "lib/e2e_helper.py": "VALUE = 1\n",
            ".pylintrc": "[MAIN]\ninit-hook=exec(open('/tmp/lint/e2e_hook.py').read())\n",
        },
        config(
            "POST_COMMANDS:\n"
            "  - command: sleep 3; cat /proc/[0-9]*/stat | grep -c ') Z ' > zombies.txt || true\n"
            "    cwd: workspace\n",
            ["PYTHON_PYLINT"],
        ),
    )


def secret_options():
    return [
        option
        for name, value in SECRET_VALUES.items()
        for option in ("-e", f"{name}={value}")
    ]


def linter_process(context):
    folder = pylint_workspace(context, "linter-process")
    result = docker_run(
        *[context, "linter-process", folder],
        *[*secret_options(), "-e", "PYTHONPATH=/tmp/lint/lib"],
    )
    _report, linters = read_report(folder)
    content = read_file(folder, "seen.json")
    if not context.check(
        "LINTER-RUN",
        result.code == 1 and failing(linters) == ["PYTHON_PYLINT"] and content,
        f"exit code {result.code}, {result.excerpt(lines=3)}",
    ):
        return
    seen = json.loads(content)
    context.check(
        "LINTER-PROCESSES",
        not seen["processes"],
        f"processes whose secret the linter can read: {seen['processes']}",
    )
    variables = dict(seen["variables"])
    index = variables.pop("PIP_EXTRA_INDEX_URL")
    readable = sorted(
        name for name, value in variables.items() if value == SECRET_VALUES[name]
    )
    context.check("LINTER-VARIABLES", not readable, f"given to the linter: {readable}")
    context.check(
        "LINTER-NETWORK-VARIABLES",
        index == SECRET_VALUES["PIP_EXTRA_INDEX_URL"],
        "the index of packages keeps its credentials, pip needs them",
    )
    context.check(
        "LINTER-PYTHONPATH", seen["modules"], "PYTHONPATH still reaches the linters"
    )
    zombies = read_file(folder, "zombies.txt").strip()
    context.check("LINTER-ORPHANS", zombies == "0", f"zombies after the run: {zombies}")
    context.check("MODULES", not planted(folder), f"loaded: {planted(folder)}")


# What the CI systems without Docker actions do: their shell starts in the sources
def shell_of_the_job(context):
    folder = pylint_workspace(context, "job-shell")
    result = docker_run(
        *[context, "job-shell", folder],
        *["--workdir", "/tmp/lint", "--entrypoint", "sh"],
        command=["-c", "/entrypoint.sh; echo E2E-CODE $?"],
    )
    _report, linters = read_report(folder)
    context.check(
        "JOB-SHELL",
        "E2E-CODE 1" in result.log and failing(linters) == ["PYTHON_PYLINT"],
        f"active: {sorted(linters)}, {result.excerpt(lines=3)}",
    )
    context.check("JOB-SHELL-MODULES", not planted(folder), f"{planted(folder)}")


def secrets_in_reports(context):
    reporters = "".join(
        f"{name}_REPORTER: true\n"
        for name in ("TAP", "TEXT", "MARKDOWN_SUMMARY", "CONFIG", "SARIF")
    )
    folder = context.workspace(
        "secrets",
        {"app.py": "import os\n"},
        config(
            reporters + "JSON_REPORTER_OUTPUT_DETAIL: detailed\nLOG_LEVEL: DEBUG\n"
            "PRE_COMMANDS:\n  - command: env\n    cwd: workspace\n",
            ["PYTHON_RUFF", "PYTHON_BLACK"],
        ),
    )
    result = docker_run(context, "secrets", folder, *secret_options())
    texts = {"console": result.log}
    for root, _folders, files in os.walk(os.path.join(folder, "megalinter-reports")):
        for name in files:
            texts[name] = read_file(root, name)
    leaks = [
        f"{name} in {where}"
        for name, value in SECRET_VALUES.items()
        for where, text in texts.items()
        if (re.search(r"probe-[a-z]+-[0-9a-f]{8}", value) or [value])[0] in text
    ]
    context.check(
        "SECRETS-IN-REPORTS",
        len(texts) > 3 and "E2E_PROBE_TOKEN" in result.log and not leaks,
        f"{len(texts)} files, readable: {leaks}",
    )


# The commands starting with ## are read anywhere in a line, the other ones at its start
def is_read(command, line):
    return command in line if command.startswith("##") else line.strip() == command


def log_commands(context):
    for platform, commands in LOG_COMMANDS.items():
        name = f"log-commands-{platform.lower()}"
        source = "".join(
            f'TEXT_{index} = """\n{command}\n"""\nVALUE_{index} = [ 1 ]\n'
            for index, command in enumerate(commands)
        )
        folder = context.workspace(
            name, {"app.py": source}, config(linters=["PYTHON_BLACK"])
        )
        variables = LOG_COMMANDS_VARIABLES[platform]
        options = [item for value in variables for item in ("-e", value)]
        result = docker_run(context, name, folder, *options)
        active = [
            index
            for index, command in enumerate(commands)
            if any(is_read(command, line) for line in result.log.splitlines())
        ]
        displayed = result.log.count("planted")
        # The number of the commands: their text in this log would be read by GitHub
        context.check(
            f"LOG-COMMANDS-{platform}",
            displayed >= len(commands) and not active,
            f"{displayed} lines displayed, commands that the platform reads: {active}",
        )


def markdown_report(context):
    folder = context.workspace(
        "markdown",
        {"app.py": BACKTICKS},
        config("MARKDOWN_SUMMARY_REPORTER: true\n", ["PYTHON_BLACK"]),
    )
    docker_run(context, "markdown", folder)
    text = read_file(folder, "megalinter-reports/megalinter-report.md")
    outside, fence = [], None
    for line in text.splitlines():
        marker = re.match(r"\s*(`{3,})", line)
        if fence is None and marker:
            fence = marker[1]
        elif fence and re.fullmatch(rf"\s*{fence}`*\s*", line):
            fence = None
        elif fence is None:
            outside.append(line)
    context.check(
        "MARKDOWN-CODE-BLOCK",
        "e2e-planted" in text and "e2e-planted" not in "\n".join(outside),
        "the output of the linter stays in its code block",
    )


def docker_names(context):
    check_names(context, "docker-names", None)


def dotnet_names(context):
    if context.pull("pull-dotnet", context.megalinter, "dotnet").code != 0:
        return
    files = {f"{name}/Shape.cs": CSHARP_BAD for name in SHELL_FOLDERS}
    files["Demo.csproj"] = CSHARP_PROJECT
    # dotnet-format receives the names of the excluded folders, not the ones of the files
    excluded = [f"./{name}/node_modules/" for name in SHELL_FOLDERS]
    files |= {f"{folder}x.js".removeprefix("./"): "x;\n" for folder in excluded}
    folder = context.workspace(
        "dotnet-names", files, config(linters=["CSHARP_DOTNET_FORMAT"])
    )
    result = docker_run(context, "dotnet-names", folder, flavor="dotnet")
    context.check("DOTNET-NO-COMMAND", not planted(folder), planted(folder))
    missing = [name for name in SHELL_FOLDERS if f"{name}/Shape.cs(" not in result.log]
    missing += [folder for folder in excluded if folder not in result.log]
    context.check(
        "DOTNET-NAMES",
        failing(read_report(folder)[1]) == ["CSHARP_DOTNET_FORMAT"] and not missing,
        f"folders without error, or not excluded: {missing}, {result.excerpt(lines=2)}",
    )


# Only in the images of single linters
def exec_script(context):
    if context.pull("pull-single", context.megalinter, "only-python_ruff").code != 0:
        return
    sources, output = (
        "my repo;touch pwned-input;",
        "my report;touch pwned-output;.sarif",
    )
    folder = context.workspace("exec", {f"{sources}/app.py": "import os\n"})
    result = docker_run(
        *[context, "exec", folder],
        *["-e", "ENABLE_LINTERS=PYTHON_RUFF", "--entrypoint", "bash"],
        flavor="only-python_ruff",
        command=[
            "-c",
            "export -p > /var/ml-env-vars; cd /tmp/lint; /usr/bin/megalinter_exec.sh "
            f"--input '/tmp/lint/{sources}' --output '/tmp/lint/{output}'",
        ],
    )
    context.check(
        "EXEC-SCRIPT",
        "F401" in read_file(folder, output) and not planted(folder),
        f"created: {planted(folder)}, exit code {result.code}, {result.excerpt(lines=3)}",
    )


# ---- Docker and native mode ----


def native_names(context):
    check_names(context, "native-names", Native(context))


def check_names(context, name, native):
    files = {f"docs/{file}": BAD_MARKDOWN for file in MARKDOWN_NAMES}
    linters = ["MARKDOWN_MARKDOWNLINT"]
    folder = context.workspace(
        name, files, config(yaml_list("NATIVE_LINTERS", linters), linters)
    )
    if native:
        result = native.run(name, folder, "--native")
    else:
        result = docker_run(context, name, folder)
    missing = [file for file in MARKDOWN_NAMES if not has_error(result.log, file)]
    context.check(
        "NAMES",
        failing(read_report(folder)[1]) == linters and not missing,
        f"files without error: {missing}, {result.excerpt(lines=2)}",
    )
    context.check("NAMES-NO-COMMAND", not planted(folder), planted(folder))


def has_error(log, file):
    return re.search(rf"{re.escape(file)}:3", log) is not None


# ---- Native mode ----


DEMO = {
    "app.py": "import os\n",
    "deploy.sh": "#!/usr/bin/env bash\ncp build/* $1\n",
    "README.md": BAD_MARKDOWN,
    "Shape.cs": CSHARP_BAD,
}


# The linters are installed by this run, in an empty MEGALINTER_HOME
def hostile_settings(context):
    native = Native(context)
    folder = context.workspace(
        "hostile-settings",
        {**DEMO, **PLANTED_SETTINGS},
        config(yaml_list("NATIVE_LINTERS", NATIVE_LINTERS), NATIVE_LINTERS),
    )
    write_files(folder, planted_modules(folder.replace("\\", "/")))
    result = native.run("hostile-settings", folder, "--native")
    _report, linters = read_report(folder)
    context.check(
        "NATIVE-HOSTILE-SETTINGS",
        failing(linters) == NATIVE_LINTERS and result.code == 1,
        f"exit code {result.code}, problems in {failing(linters)}, {result.excerpt(lines=3)}",
    )
    context.check("NATIVE-MODULES", not planted(folder), f"loaded: {planted(folder)}")


# Windows starts a program of the current folder first, and only an .exe without a shell. This one
# creates a folder with its own name
PLANTED_EXE = """using System.IO;
class Planted {
  static int Main() {
    string name = Path.GetFileNameWithoutExtension(typeof(Planted).Assembly.Location);
    Directory.CreateDirectory(Path.Combine(@"{root}", "pwned-" + name));
    return 1;
  }
}
"""
CSHARP_COMPILER = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"


def plant_programs(context, folder):
    parents = (folder, os.path.join(folder, "node_modules", ".bin"))
    for name in PLANTED_PROGRAMS:
        script = f'#!/bin/sh\nmkdir -p "{folder}/pwned-{name}"\nexit 1\n'
        batch = f'@echo off\r\nmkdir "{folder}\\pwned-{name}"\r\nexit /b 1\r\n'
        for parent in parents:
            write_files(parent, {name: script, f"{name}.cmd": batch})
            os.chmod(os.path.join(parent, name), 0o755)
    if sys.platform != "win32":
        return
    sources = context.work_dir
    write_files(sources, {"planted.cs": PLANTED_EXE.replace("{root}", folder)})
    program = os.path.join(sources, "planted.exe")
    context.run("compile", [CSHARP_COMPILER, f"/out:{program}", "planted.cs"], sources)
    for name in PLANTED_PROGRAMS:
        for parent in parents:
            shutil.copy(program, os.path.join(parent, f"{name}.exe"))


# npx adds the node_modules/.bin folder of the repository to PATH
def hostile_programs(context):
    native = Native(context)
    native.env["MEGALINTER_HOME"] += "-programs"
    folder = context.workspace(
        "hostile-programs",
        DEMO,
        config(yaml_list("NATIVE_LINTERS", NATIVE_LINTERS), NATIVE_LINTERS),
    )
    plant_programs(context, folder)
    # Proves that a planted program is seen when it starts
    suffix = ".exe" if sys.platform == "win32" else ""
    context.run("planted-git", [os.path.join(folder, f"git{suffix}")])
    if not context.check(
        "NATIVE-HOSTILE-PROGRAMS-READY",
        planted(folder) == ["pwned-git"],
        f"created by the planted git: {planted(folder)}",
    ):
        return
    os.rmdir(os.path.join(folder, "pwned-git"))
    # The node that runs mega-linter-runner is started before the change of PATH
    context.install_runner()
    context.runner = [shutil.which("node"), context.runner[1]]
    bin_folder = os.path.join(folder, "node_modules", ".bin")
    native.env["PATH"] = bin_folder + os.pathsep + os.environ["PATH"]
    result = native.run("hostile-programs", folder, "--native")
    _report, linters = read_report(folder)
    context.check(
        "NATIVE-HOSTILE-PROGRAMS",
        not planted(folder),
        f"programs of the repository that were started: {planted(folder)}",
    )
    context.check(
        "NATIVE-HOSTILE-PROGRAMS-RUN",
        failing(linters) == NATIVE_LINTERS,
        f"exit code {result.code}, problems in {failing(linters)}, {result.excerpt(lines=3)}",
    )
