# Shared by the scenarios: commands with their log, workspaces, checks and measures.
# Only the standard library: these scripts also run on the computer of the user (local-native)
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

OK, WARN, FAIL, SKIP = "OK", "WARN", "FAIL", "SKIP"
MEGALINTER_REPO = "oxsecurity/megalinter"
IMAGE_ROOT = "ghcr.io/oxsecurity/megalinter"
# The beta git tag is old: only the images of the beta version are kept up to date
SOURCE_REFS = {"beta": "main"}
ANSI_REGEX = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# GitHub Actions variables would point MegaLinter to the checkout of the test repository.
# The virtual environment of this script must not be used by the uv calls of native mode.
# The sessions of the claude-plugin scenario must not inherit the one that started the driver
HIDDEN_ENV_PREFIXES = (
    *("GITHUB_", "RUNNER_", "ACTIONS_", "E2E_", "VIRTUAL_ENV"),
    *("CLAUDE", "ANTHROPIC_"),
)


class CommandResult:
    def __init__(self, code, seconds, log):
        self.code = code
        self.seconds = seconds
        self.log = log

    def excerpt(self, pattern=None, lines=6):
        content = [line.strip() for line in self.log.splitlines() if line.strip()]
        if pattern:
            found = [line for line in content if re.search(pattern, line)]
            content = found or content
        return " | ".join(line[:200] for line in content[-lines:])


class Context:
    def __init__(self, scenario, job, args, output_dir, versions):
        self.scenario = scenario
        self.job = job
        self.args = args
        self.megalinter = versions["megalinter"]
        self.runner_version = versions["runner"]
        self.reference = versions["reference"]
        self.source_ref = SOURCE_REFS.get(self.megalinter, self.megalinter)
        self.output_dir = os.path.abspath(output_dir)
        self.logs_dir = os.path.join(self.output_dir, "logs")
        os.makedirs(self.logs_dir, exist_ok=True)
        # realpath: on macOS the temporary folder is a symbolic link, on Windows it can have a
        # short name (RUNNER~1)
        self.work_dir = os.path.realpath(tempfile.mkdtemp(prefix="megalinter-e2e-"))
        self.checks = []
        self.metrics = {}
        self.secrets = []
        self.runner = None
        self.started = time.time()

    # ---- Results ----

    def record(self, check_id, status, detail=""):
        detail = self.redact(" ".join(str(detail).split()))[:900]
        self.checks.append({"id": check_id, "status": status, "detail": detail})
        print(f"[{status}] {check_id}: {detail}", flush=True)
        self.save()

    def check(self, check_id, condition, detail="", otherwise=FAIL):
        self.record(check_id, OK if condition else otherwise, detail)
        return bool(condition)

    def metric(self, name, value, unit, reference=None):
        self.metrics[name] = {"value": round(value, 2), "unit": unit}
        if reference is not None:
            self.metrics[name]["reference"] = round(reference, 2)
        self.save()

    def save(self):
        with open(
            os.path.join(self.output_dir, "results.json"), "w", encoding="utf-8"
        ) as file:
            json.dump(
                {
                    "scenario": self.scenario,
                    "job": self.job,
                    "platform": f"{sys.platform}/{platform.machine().lower()}",
                    "seconds": round(time.time() - self.started),
                    "checks": self.checks,
                    "metrics": self.metrics,
                },
                file,
                indent=2,
            )

    # The logs are public artifacts of a public repository
    def redact(self, text):
        # The longest first: a short value inside another one would leave the rest of it readable
        for secret in sorted(self.secrets, key=len, reverse=True):
            text = text.replace(secret, "***")
        return text

    # ---- Commands ----

    def run(self, name, command, cwd=None, env=None, timeout=3600, clean_env=True):
        environment = {
            key: value
            for key, value in os.environ.items()
            if not (clean_env and key.startswith(HIDDEN_ENV_PREFIXES))
        }
        environment.update(env or {})
        executable = shutil.which(command[0], path=environment.get("PATH"))
        started = time.perf_counter()
        try:
            code, output = run_process(
                [executable or command[0], *command[1:]],
                timeout,
                cwd=cwd or self.work_dir,
                env=environment,
            )
        except OSError as error:
            code, output = 127, str(error).encode()
        seconds = time.perf_counter() - started
        log = self.redact(ANSI_REGEX.sub("", output.decode("utf-8", "replace")))
        with open(
            os.path.join(self.logs_dir, f"{name}.log"), "w", encoding="utf-8"
        ) as file:
            file.write(self.redact(f"$ {' '.join(command)}\n"))
            file.write(log + f"\nexit code {code}, {seconds:.1f} s\n")
        print(f"      {name}: exit code {code}, {seconds:.1f} s", flush=True)
        return CommandResult(code, seconds, log)

    def install_runner(self):
        if self.runner is None:
            prefix = os.path.join(self.work_dir, "runner")
            os.makedirs(prefix)
            result = self.run(
                "runner-install",
                ["npm", "install", "--prefix", prefix, "--no-audit", "--no-fund"]
                + [f"mega-linter-runner@{self.runner_version}"],
            )
            package = os.path.join(prefix, "node_modules", "mega-linter-runner")
            entry = os.path.join(package, "lib", "index.js")
            if not os.path.isfile(entry):
                self.record("RUNNER-INSTALL", FAIL, result.excerpt("npm (ERR|error)"))
                raise SystemExit(1)
            self.runner = ["node", entry]
        return self.runner

    def run_runner(self, name, workspace, *args, **options):
        return self.run(name, [*self.install_runner(), *args], cwd=workspace, **options)

    # Lints with the image of a version. Docker writes files owned by root in the workspace
    def lint(self, name, workspace, *args, version=None, flavor="python", **options):
        image = f"{IMAGE_ROOT}{'' if flavor == 'all' else '-' + flavor}"
        image += f":{version or self.megalinter}"
        result = self.run_runner(
            name, workspace, "--image", image, "--nodockerpull", *args, **options
        )
        self.own(workspace)
        return result

    def pull(self, name, version, flavor="python", otherwise=FAIL):
        image = f"{IMAGE_ROOT}{'' if flavor == 'all' else '-' + flavor}:{version}"
        result = self.run(name, ["docker", "pull", "--quiet", image])
        if result.code != 0:
            self.record(name.upper(), otherwise, result.excerpt())
        return result

    def own(self, folder):
        if sys.platform == "linux" and shutil.which("sudo"):
            owner = f"{os.getuid()}:{os.getgid()}"
            # -n: on the computer of the user, never wait for a password
            subprocess.run(["sudo", "-n", "chown", "-R", owner, folder], check=False)

    # ---- Workspaces ----

    def workspace(self, name, files, config=None, commit=True):
        folder = os.path.join(self.work_dir, "workspaces", name)
        os.makedirs(folder)
        write_files(folder, files)
        if config is not None:
            write_files(folder, {".mega-linter.yml": config})
        self.git(folder, "init", "-q", "-b", "main")
        self.git(folder, "config", "user.name", "MegaLinter e2e")
        self.git(folder, "config", "user.email", "e2e@example.com")
        self.git(folder, "config", "core.autocrlf", "false")
        self.git(folder, "config", "commit.gpgsign", "false")
        write_files(folder, {".git/info/exclude": "megalinter-reports/\n"})
        if commit:
            self.git(folder, "add", ".")
            self.git(folder, "commit", "-q", "--no-verify", "-m", "Demo project")
        return folder

    # Sources of the MegaLinter repository, at the tested version. The fixtures holding fake
    # secrets are fetched by each job: GitHub refuses them in a push to the test repository
    def megalinter_sources(self, *folders):
        destination = os.path.join(self.work_dir, "megalinter-sources")
        self.run(
            "sources-clone",
            ["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse"]
            + ["--branch", self.source_ref]
            + [f"https://github.com/{MEGALINTER_REPO}.git", destination],
        )
        self.run(
            "sources-checkout",
            ["git", "sparse-checkout", "set", *folders],
            cwd=destination,
        )
        return destination

    @staticmethod
    def git(folder, *args, check=True):
        result = subprocess.run(
            ["git", *args], cwd=folder, capture_output=True, text=True, check=False
        )
        if check and result.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout

    def cleanup(self):
        self.own(self.work_dir)
        shutil.rmtree(self.work_dir, onerror=force_remove)


# Exit code and output of a command, 124 after the timeout
def run_process(command, timeout, **options):
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        **options,
    ) as process:
        try:
            output, _errors = process.communicate(timeout=timeout)
            return process.returncode, output
        except subprocess.TimeoutExpired as error:
            output = error.stdout or b""
            if sys.platform == "win32":
                # The children keep the output open: reading it would wait for their end
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                    capture_output=True,
                    check=False,
                )
                output, _errors = process.communicate()
            return 124, output + b"\nE2E: timeout"
        finally:
            process.kill()


# Git writes its objects read-only: Windows refuses to delete them
def force_remove(function, path, _error):
    try:
        os.chmod(path, stat.S_IWRITE)
        function(path)
    except OSError:
        pass


def write_files(folder, files):
    for name, content in files.items():
        path = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(content)


def read_file(folder, name):
    path = os.path.join(folder, *name.split("/"))
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as file:
        return file.read()


# The linters of the JSON report by key. Empty when there is no report
def read_report(folder, reports="megalinter-reports"):
    content = read_file(folder, f"{reports}/mega-linter-report.json")
    if content == "":
        return {}, {}
    report = json.loads(content)
    return report, {linter["name"]: linter for linter in report.get("linters", [])}


def failing(linters):
    return sorted(
        name for name, linter in linters.items() if linter.get("status") != "success"
    )
