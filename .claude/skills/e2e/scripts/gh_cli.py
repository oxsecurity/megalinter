# Calls of the gh command line. Not named github: this folder is in the path of the unit tests,
# where it would replace PyGithub
import json
import shutil
import subprocess
import time

# Answers of GitHub worth another try
TRANSIENT = (
    "HTTP 5",
    "timeout",
    "timed out",
    "connection",
    "EOF",
    "TLS",
    "getaddrinfo",
)


def run(command, cwd=None, check=True, retries=4, input_text=None, before_retry=None):
    for attempt in range(retries):
        if attempt and before_retry:
            before_retry()
        result = subprocess.run(
            command,
            cwd=cwd,
            input=input_text,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            return result.stdout
        if not any(text in result.stderr for text in TRANSIENT):
            break
        time.sleep(10 * (attempt + 1))
    if check:
        raise RuntimeError(f"{' '.join(command[:4])}: {result.stderr.strip()[:500]}")
    return ""


def gh(*args, **options):
    return run(["gh", *args], **options)


def api(path, *args, **options):
    output = gh("api", path, *args, **options)
    return json.loads(output) if output.strip() else None


def git(folder, *args, **options):
    return run(["git", *args], cwd=folder, **options)


# Waits for the runs matching a condition, and returns the first one once completed
def wait_run(repository, query, matches, timeout, appear_timeout=300):
    started = time.time()
    found = None
    while time.time() - started < timeout:
        answer = api(f"repos/{repository}/actions/runs?per_page=50{query}", check=False)
        runs = [
            item for item in (answer or {}).get("workflow_runs", []) if matches(item)
        ]
        if runs:
            found = runs[0]
            if found["status"] == "completed":
                return found
        # Once seen, the run exists: an empty answer is only a failed call
        elif found is None and time.time() - started > appear_timeout:
            return None
        time.sleep(20)
    return found


def download_artifacts(repository, run_id, folder):
    # gh never overwrites a file: a retry after a partial download needs an empty folder
    gh(
        *["run", "download", str(run_id), "-R", repository, "-D", folder],
        before_retry=lambda: shutil.rmtree(folder, ignore_errors=True),
    )
