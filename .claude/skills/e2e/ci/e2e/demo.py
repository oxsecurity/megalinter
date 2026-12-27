# Sources linted by the scenarios. They are written here as text, so that MegaLinter does not
# find their planted problems when it lints its own repository

LINTERS = [
    "BASH_SHELLCHECK",
    "MARKDOWN_MARKDOWNLINT",
    "PYTHON_BLACK",
    "PYTHON_RUFF",
    "REPOSITORY_BETTERLEAKS",
    "YAML_YAMLLINT",
]
# The ones finding a problem in DEMO_FILES
FAILING_LINTERS = [linter for linter in LINTERS if linter != "REPOSITORY_BETTERLEAKS"]
# All the linters but the one running in project mode
FILE_LINTERS = FAILING_LINTERS

FIXABLE_PYTHON = "import os\nimport sys\n\n\ndef first( values ):\n    return values[ 0 ]\n\n\nprint(first(sys.argv))\n"
FIXED_PYTHON = "import sys\n\n\ndef first(values):\n    return values[0]\n\n\nprint(first(sys.argv))\n"
UNFIXABLE_PYTHON = "def total(values):\n    return sum(values) + missing_name\n"

DEMO_FILES = {
    "README.md": "# Demo project\n\nSources of the MegaLinter e2e scenarios.\n\n"
    "### Usage\n\nSee https://megalinter.io and run `python src/app.py`.\n",
    "config/settings.yml": "---\nserver:\n    host: localhost   \n    port: 8080\n    port: 8081\n",
    "scripts/deploy.sh": "#!/usr/bin/env bash\ntarget=$1\ncp build/* $target\n",
    "src/app.py": FIXABLE_PYTHON,
    "src/totals.py": UNFIXABLE_PYTHON,
}

# The files of DEMO_FILES where each linter finds its problems
PROBLEM_FILES = {
    "BASH_SHELLCHECK": ["scripts/deploy.sh"],
    "MARKDOWN_MARKDOWNLINT": ["README.md"],
    "PYTHON_BLACK": ["src/app.py"],
    "PYTHON_RUFF": ["src/app.py", "src/totals.py"],
    "YAML_YAMLLINT": ["config/settings.yml"],
}

CLEAN_FILES = {
    "README.md": "# Demo project\n\nSources of the MegaLinter e2e scenarios.\n",
    "config/settings.yml": "---\nserver:\n  host: localhost\n",
    "scripts/deploy.sh": '#!/usr/bin/env bash\ntarget="$1"\ncp build/* "$target"\n',
    "src/app.py": FIXED_PYTHON,
}


# The linters whose findings are not in the files that have the problems. A failure that could
# not be read is given to a file that has nothing to do with it
def misplaced_findings(linters):
    misplaced = {}
    for name, expected in PROBLEM_FILES.items():
        findings = linters.get(name, {}).get("findings") or []
        files = sorted({str(finding.get("file")) for finding in findings})
        if files != expected:
            misplaced[name] = files
    return misplaced


def yaml_list(name, values):
    return f"{name}:\n" + "".join(f"  - {value}\n" for value in values)


def config(extra="", linters=None):
    return (
        "---\n"
        + yaml_list("ENABLE_LINTERS", linters or LINTERS)
        + "SHOW_ELAPSED_TIME: true\nJSON_REPORTER: true\nFLAVOR_SUGGESTIONS: false\n"
        + extra
    )
