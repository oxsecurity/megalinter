# Comparison of the measures, history of the runs, and report
import json
import os
import re
import statistics
import unicodedata

OK, WARN, FAIL, SKIP = "OK", "WARN", "FAIL", "SKIP"
ORDER = {FAIL: 0, WARN: 1, SKIP: 2, OK: 3}
# (relative, absolute) increase: both must be exceeded
THRESHOLDS = {
    "MB": {WARN: (0.05, 20), FAIL: (0.10, 50)},
    "s": {WARN: (0.10, 1.5), FAIL: (0.25, 3)},
}
# The network, or a single run on a shared machine: a slower measure is only a warning.
# Durations only: the names of the images contain "lint"
NOISY_METRICS = ("pull", "install", "setup", "build", "lint", "hook-")
HISTORY_RUNS = 5
REPOSITORY_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), *[os.pardir] * 4)
)


def compare(value, baseline, unit):
    delta = value - baseline
    for status in (FAIL, WARN):
        relative, absolute = THRESHOLDS[unit][status]
        if delta > baseline * relative and delta > absolute:
            return status
    return OK


def is_noisy(name, unit):
    return unit == "s" and any(word in name for word in NOISY_METRICS)


def metric_status(name, metric, past):
    statuses = []
    if metric.get("reference") is not None:
        status = compare(metric["value"], metric["reference"], metric["unit"])
        noisy = is_noisy(name, metric["unit"])
        statuses.append(WARN if status == FAIL and noisy else status)
    if past is not None:
        status = compare(metric["value"], past, metric["unit"])
        # The runners are not equally fast every day
        statuses.append(WARN if status == FAIL and metric["unit"] == "s" else status)
    return min(statuses, key=ORDER.get) if statuses else OK


def read_history(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


# Median of the last runs of the same version name (beta with beta)
def past_value(history, megalinter, name):
    values = [
        run["metrics"][name]
        for run in history
        if run["megalinter"] == megalinter and name in run["metrics"]
    ]
    return statistics.median(values[-HISTORY_RUNS:]) if values else None


# The last attempt of each scenario gives the result. A failure is confirmed once it happened
# in two attempts
def collect(run_dir, scenarios):
    collected = {}
    for scenario in scenarios:
        folder = os.path.join(run_dir, "results", scenario)
        attempts = []
        numbers = (
            sorted(int(name) for name in os.listdir(folder))
            if os.path.isdir(folder)
            else []
        )
        for number in numbers:
            jobs = []
            for root, _folders, files in os.walk(os.path.join(folder, str(number))):
                if "results.json" in files:
                    with open(
                        os.path.join(root, "results.json"), encoding="utf-8"
                    ) as file:
                        jobs.append(json.load(file))
            attempts.append(sorted(jobs, key=lambda job: job["job"]))
        collected[scenario] = attempts
    return collected


def failures(jobs):
    return {
        (job["job"], check["id"])
        for job in jobs
        for check in job["checks"]
        if check["status"] == FAIL
    }


def analyze(collected, history, megalinter):
    findings, measures, counts = [], [], {}
    for scenario, attempts in collected.items():
        counts[scenario] = dict.fromkeys(ORDER, 0)
        # No attempt, or one without any result: never a success
        if not attempts or not attempts[-1]:
            counts[scenario][SKIP] += 1
            continue
        for job in attempts[-1]:
            for check in job["checks"]:
                counts[scenario][check["status"]] += 1
                if check["status"] == OK:
                    continue
                key = (job["job"], check["id"])
                failed = sum(key in failures(attempt) for attempt in attempts)
                findings.append(
                    {**check, "scenario": scenario, "job": job["job"]}
                    | {"failed": failed, "attempts": len(attempts)}
                )
            for name, metric in job["metrics"].items():
                full_name = f"{scenario}/{job['job']}/{name}"
                past = past_value(history, megalinter, full_name)
                status = metric_status(name, metric, past)
                counts[scenario][status] += 1 if status != OK else 0
                measures.append(
                    {**metric, "name": full_name, "past": past, "status": status}
                )
    findings.sort(key=lambda item: (ORDER[item["status"]], item["scenario"]))
    measures.sort(key=lambda item: (ORDER[item["status"]], item["name"]))
    return findings, measures, counts


def worst_status(counts):
    present = [status for status in ORDER if any(c[status] for c in counts.values())]
    return present[0] if present else SKIP


# Columns of a terminal: an emoji or a CJK character takes two
def display_width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "FW" else 1 for c in text)


def table_cell(value):
    text = str(value).replace("|", "\\|")
    return re.sub(
        r"(?<![<(\"'`])\bhttps?://[^\s<>|\\]+[^\s<>|\\.,;:!?)\"'`]", r"<\g<0>>", text
    )


# Aligned like the Markdown formatter of the repository does, with the links it expects
def table(headers, rows):
    lines = [[table_cell(cell) for cell in line] for line in [headers, *rows]]
    widths = [max(map(display_width, column)) for column in zip(*lines)]
    text = [
        "| "
        + " | ".join(c + " " * (w - display_width(c)) for c, w in zip(line, widths))
        + " |"
        for line in lines
    ]
    text.insert(1, "|" + "|".join("-" * (width + 2) for width in widths) + "|")
    return "\n".join(text)


def change(value, baseline):
    if baseline is None:
        return ""
    if not baseline:
        return "new"
    return f"{baseline:g} ({(value - baseline) / baseline:+.0%})"


# As is, escaped (repr, JSON in JSON), with slashes, and with the drive of Git Bash (/c/Users)
def path_regex(folder):
    drive, path = os.path.splitdrive(folder)
    names = [re.escape(name) for name in re.split(r"[\\/]+", path) if name]
    start = f"(?:{re.escape(drive)}|/{re.escape(drive[0])})" if drive else ""
    return start + "".join(rf"[\\/]+{name}" for name in names)


# The report is committed in a public repository: no folder of this computer, nor its user name
def hide_local_paths(text):
    folders = {REPOSITORY_ROOT: "(repository)", os.path.expanduser("~"): "~"}
    for folder, name in folders.items():
        if folder == os.path.dirname(folder):
            continue
        text = re.sub(path_regex(folder), name, text, flags=re.IGNORECASE)
    return text


def build_report(state, findings, measures, counts):
    megalinter = state["megalinter"]
    lines = [
        f"# MegaLinter e2e: {state['run']}",
        "",
        f"- Result: **{worst_status(counts)}**",
        f"- MegaLinter `{megalinter}`, mega-linter-runner `{state['runner']}`, compared with `{state['reference']}`",
        f"- Level: {state['level']}",
        f"- Test repository: {state['repository']}",
        "",
        "## Scenarios",
        "",
        table(
            ["Scenario", *ORDER],
            [
                [name, *(count[status] for status in ORDER)]
                for name, count in counts.items()
            ],
        ),
        "",
        "## Failures, warnings and skipped checks",
        "",
    ]
    if findings:
        rows = [
            [
                item["status"],
                f"{item['scenario']} / {item['job']}",
                item["id"],
                f"{item['failed']}/{item['attempts']}" if item["failed"] else "",
                # Before the table is aligned
                hide_local_paths(item["detail"]),
            ]
            for item in findings
        ]
        lines.append(table(["Status", "Job", "Check", "Failed", "Detail"], rows))
    else:
        lines.append("None.")
    regressions = [item for item in measures if item["status"] != OK]
    lines += ["", "## Measures over the thresholds", ""]
    headers = ["Status", "Measure", "Value", f"{state['reference']}", "Previous runs"]
    lines.append(table(headers, measure_rows(regressions)) if regressions else "None.")
    others = [item for item in measures if item["status"] == OK]
    if others:
        lines += ["", "## Other measures", "", table(headers, measure_rows(others))]
    return hide_local_paths("\n".join(lines) + "\n")


def measure_rows(measures):
    return [
        [
            item["status"],
            item["name"],
            f"{item['value']:g} {item['unit']}",
            change(item["value"], item.get("reference")),
            change(item["value"], item["past"]),
        ]
        for item in measures
    ]


def history_entry(state, measures, counts):
    return {
        "run": state["run"],
        "megalinter": state["megalinter"],
        "runner": state["runner"],
        "reference": state["reference"],
        "level": state["level"],
        "scenarios": list(counts),
        "result": worst_status(counts),
        "metrics": {
            item["name"]: item["value"]
            for item in sorted(measures, key=lambda item: item["name"])
        },
    }


# One line by run: reporting a run again replaces its line
def save_history(path, entry):
    history = [run for run in read_history(path) if run["run"] != entry["run"]]
    history = sorted([*history, entry], key=lambda run: run["run"])
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for run in history:
            file.write(json.dumps(run, separators=(",", ":")) + "\n")
