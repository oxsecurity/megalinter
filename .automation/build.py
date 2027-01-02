# !/usr/bin/env python3
"""
Automatically generate source code ,descriptive files Dockerfiles and documentation
"""

# pylint: disable=import-error
import glob
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from functools import lru_cache
from html import escape as html_escape
from pathlib import Path
from shutil import copyfile, which
from typing import Any
from urllib import parse as parse_urllib

import git
import jsonschema
import markdown
import megalinter
import requests
import webpreview
import yaml
from agent_plugin_manifests import sync as sync_agent_plugin_manifests
from bs4 import BeautifulSoup
from docker_pulls_chart import generate_docker_pulls_chart
from docker_stats import update_docker_pulls_counter
from giturlparse import parse
from megalinter import config, plugin_audit, plugin_factory, plugin_trust, utils
from megalinter.constants import (
    DEFAULT_DOCKERFILE_APK_PACKAGES,
    DEFAULT_DOCKERFILE_ARGS,
    DEFAULT_DOCKERFILE_BUILD_APK_PACKAGES,
    DEFAULT_DOCKERFILE_GEM_APK_PACKAGES,
    DEFAULT_DOCKERFILE_GEM_ARGS,
    DEFAULT_DOCKERFILE_NPM_APK_PACKAGES,
    DEFAULT_DOCKERFILE_NPM_ARGS,
    DEFAULT_DOCKERFILE_PIP_ARGS,
    DEFAULT_DOCKERFILE_PIPENV_ARGS,
    DEFAULT_DOCKERFILE_RUST_ARGS,
    DEFAULT_RELEASE,
    DEFAULT_REPORT_FOLDER_NAME,
    DESCRIPTOR_YAML_LOADER,
    ML_DOC_URL_BASE,
    ML_DOCKER_IMAGE_WITH_HOST,
    ML_REPO,
    ML_REPO_URL,
    PLUGIN_TRUST_DISCLAIMER,
)
from megalinter.native.catalog import load_native_specs
from megalinter.native.manual_install import manual_install_groups
from megalinter.native.resolve import NATIVE_PLATFORMS, spec_from_linter
from megalinter.native.spec import validate_all
from megalinter.removed_linters import (
    REMOVED_DESCRIPTORS,
    REMOVED_LINTER_ALIASES,
    REMOVED_LINTERS,
    is_removed_related_variable,
)
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from webpreview import web_preview

RELEASE = "--release" in sys.argv
UPDATE_STATS = "--stats" in sys.argv or RELEASE is True
UPDATE_DOC = "--doc" in sys.argv or RELEASE is True
UPDATE_DEPENDENTS = "--dependents" in sys.argv
FORCE_UPDATE_DEPENDENTS = os.environ.get("FORCE_UPDATE_DEPENDENTS", "") == "true"
DEPENDENTS_MAX_AGE_DAYS = 7
UPDATE_CHANGELOG = "--changelog" in sys.argv
IS_LATEST = "--latest" in sys.argv
DELETE_DOCKERFILES = "--delete-dockerfiles" in sys.argv
DELETE_TEST_CLASSES = "--delete-test-classes" in sys.argv
CUSTOM_FLAVOR = "--custom-flavor" in sys.argv

# Release args management
if RELEASE is True:
    RELEASE_TAG = sys.argv[sys.argv.index("--release") + 1]
    if "v" not in RELEASE_TAG:
        RELEASE_TAG = "v" + RELEASE_TAG
    VERSION = RELEASE_TAG.replace("v", "")
    VERSION_V = "v" + VERSION
elif "--version" in sys.argv:
    VERSION = sys.argv[sys.argv.index("--version") + 1].replace("v", "")
    VERSION_V = "v" + VERSION
else:
    VERSION = "beta"
    VERSION_V = VERSION
# latest management
if IS_LATEST is True:
    VERSION_URL_SEGMENT = "latest"
else:
    VERSION_URL_SEGMENT = VERSION


MKDOCS_URL_ROOT = ML_DOC_URL_BASE + VERSION_URL_SEGMENT

BRANCH = "main"
URL_ROOT = ML_REPO_URL + "/tree/" + BRANCH
URL_RAW_ROOT = ML_REPO_URL + "/raw/" + BRANCH
TEMPLATES_URL_ROOT = URL_ROOT + "/TEMPLATES"
DOCS_URL_ROOT = URL_ROOT + "/docs"
DOCS_URL_DESCRIPTORS_ROOT = DOCS_URL_ROOT + "/descriptors"
DOCS_URL_FLAVORS_ROOT = DOCS_URL_ROOT + "/flavors"
DOCS_URL_RAW_ROOT = URL_RAW_ROOT + "/docs"
REPO_HOME = os.path.dirname(os.path.abspath(__file__)) + os.path.sep + ".."
REPO_ICONS = REPO_HOME + "/docs/assets/icons"
REPO_IMAGES = REPO_HOME + "/docs/assets/images"

VERSIONS_FILE = REPO_HOME + "/.automation/generated/linter-versions.json"
LICENSES_FILE = REPO_HOME + "/.automation/generated/linter-licenses.json"
USERS_FILE = REPO_HOME + "/.automation/generated/megalinter-users.json"
HELPS_FILE = REPO_HOME + "/.automation/generated/linter-helps.json"
LINKS_PREVIEW_FILE = REPO_HOME + "/.automation/generated/linter-links-previews.json"
PLUGINS_FILE = REPO_HOME + "/.automation/plugins.yml"
PLUGINS_AUDIT_FILE = REPO_HOME + "/.automation/generated/plugins-audit.json"
DOCS_PLUGINS_DIR = REPO_HOME + "/docs/plugins"
FLAVORS_DIR = REPO_HOME + "/flavors"
LINTERS_DIR = REPO_HOME + "/linters"
GLOBAL_FLAVORS_FILE = REPO_HOME + "/megalinter/descriptors/all_flavors.json"

# Files of npm packages that node never loads at runtime: source maps, type
# declarations and package-manager metadata. TypeScript's own lib declarations
# and @types are kept, as type-aware linting reads them
NPM_UNUSED_FILES_CLEANUP_COMMAND = (
    'find {path} -type f \\( -name "*.map" -o -name "*.d.ts" -o -name "*.d.mts"'
    ' -o -name "*.d.cts" -o -name ".npmignore" -o -name ".travis.yml"'
    ' -o -name "package-lock.json" -o -name ".package-lock.json" \\)'
    ' -not -path "*/typescript/lib/*" -not -path "*/@types/*" -delete'
)

# Docker Hub mirroring is disabled: MegaLinter is published to ghcr.io only, and
# Docker Hub stays at v9.4.0. The links and badges reading Docker Hub are commented
# out in this file: uncomment them if the images are published there again
# BASE_SHIELD_IMAGE_LINK = "https://img.shields.io/docker/image-size"
# BASE_SHIELD_COUNT_LINK = "https://img.shields.io/docker/pulls"

DESCRIPTOR_JSON_SCHEMA = (
    f"{REPO_HOME}/megalinter/descriptors/schemas/megalinter-descriptor.jsonschema.json"
)
CONFIG_JSON_SCHEMA = f"{REPO_HOME}/megalinter/descriptors/schemas/megalinter-configuration.jsonschema.json"
CUSTOM_FLAVOR_JSON_SCHEMA = f"{REPO_HOME}/megalinter/descriptors/schemas/megalinter-custom-flavor.jsonschema.json"
OWN_MEGALINTER_CONFIG_FILE = f"{REPO_HOME}/.mega-linter.yml"

IDE_LIST = {
    "atom": {"label": "Atom", "url": "https://atom.io/"},
    "brackets": {"label": "Brackets", "url": "https://brackets.io/"},
    "eclipse": {"label": "Eclipse", "url": "https://www.eclipse.org/"},
    "emacs": {"label": "Emacs", "url": "https://www.gnu.org/software/emacs/"},
    "idea": {
        "label": "IDEA",
        "url": "https://www.jetbrains.com/products.html#type=ide",
    },
    "sublime": {"label": "Sublime Text", "url": "https://www.sublimetext.com/"},
    "vim": {"label": "vim", "url": "https://www.vim.org/"},
    "vscode": {"label": "Visual Studio Code", "url": "https://code.visualstudio.com/"},
}

# Vulnerability database settings of the trivy linters, added to the generated
# MegaLinter configuration schema from their descriptor variables
TRIVY_DB_SCHEMA_LINTERS = ["REPOSITORY_TRIVY", "REPOSITORY_TRIVY_SBOM"]
TRIVY_DB_SCHEMA_VARIABLE_TITLES = {
    "DB_REPOSITORIES": "Vulnerability database repositories",
    "JAVA_DB_REPOSITORIES": "Java vulnerability database repositories",
    "DB_RETRY_ATTEMPTS": "Vulnerability database download attempts",
    "DB_RETRY_INITIAL_DELAY": "Vulnerability database first retry delay",
    "DB_RETRY_MAX_DELAY": "Vulnerability database maximum retry delay",
}

# Logos of the README and of the home page: (icon, label, page of /docs)
INTEGRATION_LOGOS = [
    ("github", "GitHub", "reporters/GitHubCommentReporter.md"),
    ("gitlab", "GitLab", "reporters/GitlabCommentReporter.md"),
    ("azure", "Azure", "reporters/AzureCommentReporter.md"),
    ("bitbucket", "Bitbucket", "reporters/BitbucketCommentReporter.md"),
    ("jenkins", "Jenkins", "install-jenkins.md"),
    ("drone", "Drone", "install-drone.md"),
    ("concourse", "Concourse", "install-concourse.md"),
    ("docker", "Docker", "install-docker.md"),
    ("sarif", "SARIF", "reporters/SarifReporter.md"),
    ("grafana", "Grafana", "observability/grafana.md"),
    ("datadog", "Datadog", "observability/datadog.md"),
    ("newrelic", "New Relic", "observability/newrelic.md"),
    ("elastic", "Elastic", "observability/elastic.md"),
]
AGENT_LOGOS = [
    ("claude", "Claude Code"),
    ("cursor", "Cursor"),
    ("github-copilot", "GitHub Copilot CLI"),
    ("codex", "Codex"),
    ("antigravity", "Antigravity"),
    ("opencode", "OpenCode"),
    ("gemini-cli", "Gemini CLI"),
    ("windsurf", "Windsurf"),
    ("cline", "Cline"),
    ("roo-code", "Roo Code"),
    ("kilo-code", "Kilo Code"),
    ("amp", "Amp"),
    ("goose", "Goose"),
    ("openhands", "OpenHands"),
    ("qwen-code", "Qwen Code"),
]
# Organizations shown in the "They use MegaLinter" carousel of the home page, in this order,
# when one of their repositories is in docs/used-by-stats.md (github-dependents-info):
# login -> label
# cspell:disable
USED_BY_ORGANIZATIONS = {
    "microsoft": "Microsoft",
    "github": "GitHub",
    "awslabs": "AWS Labs",
    "GoogleCloudPlatform": "Google Cloud",
    "Boeing": "Boeing",
    "NationalSecurityAgency": "NSA",
    "cisagov": "CISA",
    "elastic": "Elastic",
    "Azure": "Microsoft Azure",
    "RedHatProductSecurity": "Red Hat",
    "nektos": "nektos/act",
    "newrelic": "New Relic",
    "philips-software": "Philips",
    "ZEISS": "ZEISS",
    "ExpediaGroup": "Expedia Group",
    "linuxfoundation": "Linux Foundation",
    "dysonltd": "Dyson",
    "XeroAPI": "Xero",
    "PRQL": "PRQL",
    "ministryofjustice": "UK Ministry of Justice",
    "GSA": "U.S. General Services Administration",
    "OpenZeppelin": "OpenZeppelin",
    "apigee": "Apigee",
    "uxlfoundation": "UXL Foundation",
    "bevyengine": "Bevy",
    "OvertureMaps": "Overture Maps",
    "argoproj-labs": "Argo",
    "input-output-hk": "Input Output",
    "rasa": "Rasa",
    "svt": "SVT",
    "pantheon-systems": "Pantheon",
    "hackclub": "Hack Club",
}
# cspell:enable
USED_BY_STATS_ROW_REGEX = re.compile(
    r'<img [^>]*src="(?P<avatar>[^"?]+)[^"]*"[^>]*>\s*&nbsp;\s*'
    r"\[(?P<owner>[^\]]+)\]\(https://github\.com/[^)]+\) / "
    r"\[(?P<repo>[^\]]+)\]\((?P<url>https://github\.com/[^)]+)\)\s*\|\s*(?P<stars>\d+)"
)
USED_BY_TOTAL_REGEX = re.compile(r"label=Used%20by&message=(?P<total>\d+)")
# The docker pulls count of this badge is updated by .automation/docker_stats.py
DOCKER_PULLS_BADGE = "https://img.shields.io/badge/docker%20pulls-30.8M-blue"

DESCRIPTORS_FOR_BUILD_CACHE = None

MAIN_DOCKERFILE = f"{REPO_HOME}/Dockerfile"

RENOVATE_CONFIG_FILE = f"{REPO_HOME}/renovate.json5"

ALPINE_VERSION = ""

MAIN_DOCKERFILE_ARGS_MAP = {}

with open(MAIN_DOCKERFILE, "r", encoding="utf-8") as main_dockerfile_file:
    main_dockerfile_content = main_dockerfile_file.read()

    match = re.search(r"FROM python:.*-alpine(\d+.\d+.?\d+)", main_dockerfile_content)

    if match:
        ALPINE_VERSION = match.group(1)
    else:
        logging.critical("No Alpine version found")

    matches = re.finditer(r"ARG (.*)=(.*)", main_dockerfile_content)

    for match in matches:
        MAIN_DOCKERFILE_ARGS_MAP[match.group(1)] = match.group(2)


# Renovate must look up the pinned apk packages in the Alpine branch of the base image
def update_renovate_alpine_branch():
    alpine_branch = ".".join(ALPINE_VERSION.split(".")[:2])
    with open(RENOVATE_CONFIG_FILE, "r", encoding="utf-8", newline="") as file:
        content = file.read()
    updated_content, replacements = re.subn(
        r"(dl-cdn\.alpinelinux\.org/alpine\?branch=v)\d+\.\d+",
        rf"\g<1>{alpine_branch}",
        content,
    )
    if replacements == 0:
        raise ValueError(f"No Alpine repository URL found in {RENOVATE_CONFIG_FILE}")
    if updated_content != content:
        with open(RENOVATE_CONFIG_FILE, "w", encoding="utf-8", newline="") as file:
            file.write(updated_content)
        logging.info(f"Updated Alpine branch to v{alpine_branch} in renovate.json5")


# Generate one Dockerfile by MegaLinter flavor
def generate_all_flavors():
    flavors = megalinter.flavor_factory.list_megalinter_flavors()

    for flavor, flavor_info in flavors.items():
        generate_flavor(flavor, flavor_info)
    update_mkdocs_and_workflow_yml_with_flavors()
    if UPDATE_STATS is True:
        try:
            update_docker_pulls_counter()
        except requests.exceptions.ConnectionError as e:
            logging.warning(
                "Connection error - Unable to update docker pull counters: " + str(e)
            )
        except Exception as e:
            logging.warning("Unable to update docker pull counters: " + str(e))
        try:
            generate_docker_pulls_chart()
        except Exception as e:
            logging.warning("Unable to generate docker pulls chart: " + str(e))


# Automatically generate Dockerfile , action.yml and upgrade all_flavors.json
def generate_flavor(flavor, flavor_info):
    descriptor_and_linters = []
    flavor_descriptors = []
    flavor_linters = []
    # Get install instructions at descriptor level
    descriptor_files = megalinter.linter_factory.list_descriptor_files()
    for descriptor_file in descriptor_files:
        descriptor = megalinter.linter_factory.build_descriptor_info(descriptor_file)
        if (
            match_flavor(descriptor, flavor, flavor_info) is True
            and "install" in descriptor
        ):
            descriptor_and_linters += [descriptor]
            flavor_descriptors += [descriptor["descriptor_id"]]
    # Get install instructions at linter level
    linters = megalinter.linter_factory.list_all_linters(({"request_id": "build"}))
    for linter in linters:
        if match_flavor(vars(linter), flavor, flavor_info) is True:
            descriptor_and_linters += [vars(linter)]
            flavor_linters += [linter.name]
    # Initialize Dockerfile
    if flavor == "all":
        dockerfile = f"{REPO_HOME}/Dockerfile"
        if RELEASE is True:
            image_release = RELEASE_TAG
            action_yml = f"""---
# Automatically {'@'}generated by build.py
name: "MegaLinter"
author: "Nicolas Vuillamy"
description: "Combine all available linters to automatically validate your sources without configuration !"
outputs:
  has_updated_sources:
    description: "0 if no source file has been updated, 1 if source files has been updated"
runs:
  using: "docker"
  image: "docker://{ML_DOCKER_IMAGE_WITH_HOST}:{image_release}"
branding:
  icon: "check"
  color: "green"
"""
            main_action_yml = "action.yml"
            Path(main_action_yml).write_text(action_yml, encoding="utf-8")
            logging.info(f"Updated {main_action_yml}")
    else:
        # Flavor json
        flavor_file = f"{FLAVORS_DIR}/{flavor}/flavor.json"
        if os.path.isfile(flavor_file):
            with open(flavor_file, "r", encoding="utf-8") as json_file:
                flavor_info = json.load(json_file)
        flavor_info["descriptors"] = flavor_descriptors
        flavor_info["linters"] = flavor_linters
        os.makedirs(os.path.dirname(flavor_file), exist_ok=True)
        with open(flavor_file, "w", encoding="utf-8") as outfile:
            json.dump(flavor_info, outfile, indent=4, sort_keys=True)
            outfile.write("\n")
        # Write in global flavors files
        if CUSTOM_FLAVOR is not True or os.path.isdir("/megalinter-builder"):
            with open(GLOBAL_FLAVORS_FILE, "r", encoding="utf-8") as json_file:
                global_flavors = json.load(json_file)
                global_flavors[flavor] = flavor_info
            with open(GLOBAL_FLAVORS_FILE, "w", encoding="utf-8") as outfile:
                json.dump(global_flavors, outfile, indent=4, sort_keys=True)
                outfile.write("\n")
        # Flavored dockerfile
        dockerfile = f"{FLAVORS_DIR}/{flavor}/Dockerfile"
        if not os.path.isdir(os.path.dirname(dockerfile)):
            os.makedirs(os.path.dirname(dockerfile), exist_ok=True)
        copyfile(f"{REPO_HOME}/Dockerfile", dockerfile)
        flavor_label = flavor_info["label"]
        comment = f"# MEGALINTER FLAVOR [{flavor}]: {flavor_label}"
        with open(dockerfile, "r+", encoding="utf-8") as f:
            first_line = f.readline().rstrip()
            if first_line.startswith("# syntax="):
                comment = f"{first_line}\n{comment}"
            else:
                f.seek(0)
            content = f.read()
            f.seek(0)
            f.truncate()
            f.write(f"{comment}\n{content}")
        # Generate action.yml
        if RELEASE is True:
            image_release = RELEASE_TAG
        else:
            image_release = DEFAULT_RELEASE
        flavor_x = f"[{flavor} flavor]"
        action_yml = f"""---
# Automatically {'@'}generated by build.py
name: "MegaLinter"
author: "Nicolas Vuillamy"
description: "{flavor_x} Combine all available linters to automatically validate your sources without configuration !"
outputs:
  has_updated_sources:
    description: "0 if no source file has been updated, 1 if source files has been updated"
runs:
  using: "docker"
  image: "docker://{ML_DOCKER_IMAGE_WITH_HOST}-{flavor}:{image_release}"
branding:
  icon: "check"
  color: "green"
"""
        flavor_action_yml = f"{FLAVORS_DIR}/{flavor}/action.yml"
        Path(flavor_action_yml).write_text(action_yml, encoding="utf-8")
        logging.info(f"Updated {flavor_action_yml}")
    extra_lines = []
    if CUSTOM_FLAVOR is True:
        current_date_time_iso = datetime.now().isoformat()
        extra_lines += [
            "ENV CUSTOM_FLAVOR=true \\",
            f"    BUILD_VERSION={os.getenv('BUILD_VERSION', 'local_build')} \\",
            f"    BUILD_DATE={os.getenv('BUILD_DATE', 'local_build')} \\",
            f"    BUILD_REVISION={os.getenv('BUILD_REVISION', 'local_build')} \\",
            f"    CUSTOM_FLAVOR_BUILD_DATE={current_date_time_iso} \\",
            f"    CUSTOM_FLAVOR_BUILD_REPO={os.getenv('CUSTOM_FLAVOR_BUILD_REPO', 'local_build')} \\",
            f"    CUSTOM_FLAVOR_BUILD_REPO_URL={os.getenv('CUSTOM_FLAVOR_BUILD_REPO_URL', 'local_build')} \\",
            f"    CUSTOM_FLAVOR_BUILD_USER={os.getenv('CUSTOM_FLAVOR_BUILD_USER', 'local_build')}",
            "",
            'LABEL com.github.actions.name="MegaLinter Custom Flavor" \\',
            f'      maintainer="{os.getenv("CUSTOM_FLAVOR_BUILD_USER", "local_build")}" \\',
            f'      org.opencontainers.image.source="{os.getenv("CUSTOM_FLAVOR_BUILD_REPO_URL", "local_build")}" \\',
            f'      org.opencontainers.image.created="{os.getenv("BUILD_DATE", "local_build")}" \\',
            f'      org.opencontainers.image.revision="{os.getenv("BUILD_REVISION", "local_build")}" \\',
            f'      org.opencontainers.image.version="{os.getenv("BUILD_VERSION", "local_build")}"',
        ]
    extra_lines += [
        "COPY entrypoint.sh /entrypoint.sh",
        "COPY sh/setup-runtime-user.sh /usr/bin/setup-runtime-user.sh",
        "RUN chmod +x entrypoint.sh && \\",
        "    chmod u+x /usr/bin/setup-runtime-user.sh",
        'ENTRYPOINT ["/bin/bash", "/entrypoint.sh"]',
    ]
    build_dockerfile(dockerfile, descriptor_and_linters, flavor, extra_lines)
    return dockerfile


# "RUN set -eu; ..." can not be appended with && to the RUN of the previous linters:
# in "install A && set -eu; install B", a failure of A is lost at the first ";",
# and the image is built without A
def starts_with_shell_options(dockerfile_run: str) -> bool:
    return re.match(r"RUN\s+(\\\s*)?set\s+-", dockerfile_run) is not None


def build_dockerfile(
    dockerfile,
    descriptor_and_linters,
    flavor,
    extra_lines,
):
    # Gather all dockerfile commands
    docker_from = []
    docker_arg = DEFAULT_DOCKERFILE_ARGS.copy()
    docker_copy = []
    docker_other = []
    all_dockerfile_items = []
    apk_packages = DEFAULT_DOCKERFILE_APK_PACKAGES.copy()
    apk_build_packages = DEFAULT_DOCKERFILE_BUILD_APK_PACKAGES.copy()
    npm_packages = []
    pip_packages = []
    pipvenv_packages = {}
    gem_packages = []
    cargo_packages = []
    is_docker_other_run = False
    for item in descriptor_and_linters:
        if "install" not in item:
            item["install"] = {}
        # Collect Dockerfile items
        if "dockerfile" in item["install"]:
            item_label = item.get("linter_name", item.get("descriptor_id", ""))
            docker_other += [f"# {item_label} installation"]
            for dockerfile_item in item["install"]["dockerfile"]:
                # FROM
                if dockerfile_item.startswith("FROM"):
                    if dockerfile_item in all_dockerfile_items:
                        dockerfile_item = (
                            "# Next FROM line commented because already managed by another linter\n"
                            "# " + "\n# ".join(dockerfile_item.splitlines())
                        )
                    docker_from += [dockerfile_item]
                # ARG
                elif dockerfile_item.startswith("ARG") or (
                    len(dockerfile_item.splitlines()) > 1
                    and dockerfile_item.splitlines()[0].startswith("# renovate: ")
                    and dockerfile_item.splitlines()[1].startswith("ARG")
                ):
                    docker_arg += [dockerfile_item]
                # COPY
                elif dockerfile_item.startswith("COPY"):
                    if dockerfile_item in all_dockerfile_items:
                        dockerfile_item = (
                            "# Next COPY line commented because already managed by another linter\n"
                            "# " + "\n# ".join(dockerfile_item.splitlines())
                        )
                    docker_copy += [dockerfile_item]
                    docker_other += [
                        "# Managed with "
                        + "\n#              ".join(dockerfile_item.splitlines())
                    ]
                # Already used item
                elif (
                    dockerfile_item in all_dockerfile_items
                    or dockerfile_item.replace(
                        "RUN ", "RUN --mount=type=secret,id=GITHUB_TOKEN "
                    )
                    in all_dockerfile_items
                ):
                    dockerfile_item = (
                        "# Next line commented because already managed by another linter\n"
                        "# " + "\n# ".join(dockerfile_item.splitlines())
                    )
                    docker_other += [dockerfile_item]
                # RUN (standalone with GITHUB_TOKEN)
                elif (
                    dockerfile_item.startswith("RUN")
                    and "GITHUB_TOKEN" in dockerfile_item
                ):
                    dockerfile_item_cmd = dockerfile_item.replace(
                        "RUN ", "RUN --mount=type=secret,id=GITHUB_TOKEN "
                    )
                    docker_other += [dockerfile_item_cmd]
                    is_docker_other_run = False
                # RUN (start)
                elif dockerfile_item.startswith("RUN") and (
                    is_docker_other_run is False
                    or starts_with_shell_options(dockerfile_item)
                ):
                    docker_other += [dockerfile_item]
                    is_docker_other_run = True
                # RUN (append)
                elif dockerfile_item.startswith("RUN") and is_docker_other_run is True:
                    dockerfile_item_cmd = dockerfile_item.replace("RUN", "    &&")
                    # Add \ in previous instruction line
                    for index, prev_instruction_line in reversed(
                        list(enumerate(docker_other))
                    ):
                        if (
                            prev_instruction_line.strip() != ""
                            and not prev_instruction_line.startswith("#")
                        ):
                            # Remove last char if \n
                            prev_instruction_line = (
                                prev_instruction_line
                                if not prev_instruction_line.endswith("\n")
                                else prev_instruction_line[:-1]
                            )
                            docker_other[index] = prev_instruction_line + " \\"
                            break
                    docker_other += [dockerfile_item_cmd]
                # Other
                else:
                    is_docker_other_run = False
                    docker_other += [dockerfile_item]
                all_dockerfile_items += [dockerfile_item]
        # Collect python packages
        if "apk" in item["install"]:
            apk_packages += item["install"]["apk"]
        # Collect build-time-only apk packages (evicted from final layers)
        if "apk_build" in item["install"]:
            apk_build_packages += item["install"]["apk_build"]
        # Collect npm packages
        if "npm" in item["install"]:
            npm_packages += item["install"]["npm"]
        # Collect python for venvs
        if "linter_name" in item and "pip" in item["install"]:
            pipvenv_packages[item["linter_name"]] = item["install"]["pip"]
        # Collect python packages
        if "pip" in item["install"]:
            pip_packages += item["install"]["pip"]
        # Collect ruby packages
        if "gem" in item["install"]:
            gem_packages += item["install"]["gem"]
        # Collect cargo packages (rust)
        if "cargo" in item["install"]:
            cargo_packages += item["install"]["cargo"]
    # Add node install if node packages are here
    if len(npm_packages) > 0:
        docker_arg += DEFAULT_DOCKERFILE_NPM_ARGS.copy()
        apk_packages += DEFAULT_DOCKERFILE_NPM_APK_PACKAGES.copy()
    # Add ruby apk packages if gem packages are here
    if len(gem_packages) > 0:
        docker_arg += DEFAULT_DOCKERFILE_GEM_ARGS.copy()
        apk_packages += DEFAULT_DOCKERFILE_GEM_APK_PACKAGES.copy()
    if len(pip_packages) > 0:
        docker_arg += DEFAULT_DOCKERFILE_PIP_ARGS.copy()
    if len(pipvenv_packages) > 0:
        docker_arg += DEFAULT_DOCKERFILE_PIPENV_ARGS.copy()
    if len(cargo_packages) > 0:
        docker_arg += DEFAULT_DOCKERFILE_RUST_ARGS.copy()
    # cargo packages: emit multi-stage builders BEFORE we compute
    # FROM/COPY blocks so the added FROM stages and COPY lines are picked up.
    # The runtime cargo install RUN (#CARGO__START block) is emitted later
    # alongside the other package-manager RUNs.
    cargo_install_command = ""
    keep_rustup = False
    if len(cargo_packages) > 0:
        rust_commands = []
        if "clippy" in cargo_packages:
            cargo_packages.remove("clippy")
            rust_commands += ["rustup component add clippy"]
            keep_rustup = True
        if "COMPILER_ONLY" in cargo_packages:
            cargo_packages = [p for p in cargo_packages if p != "COMPILER_ONLY"]
            keep_rustup = True
            if not rust_commands:
                rust_commands += [
                    'echo "No cargo package to install, we just need rust for dependencies"'
                ]
        for cargo_pkg in list(dict.fromkeys(cargo_packages)):
            m = re.match(r"^([\w.+-]+)@\$\{(\w+)\}$", cargo_pkg)
            if m:
                crate_name, arg_name = m.group(1), m.group(2)
            else:
                crate_name, arg_name = cargo_pkg.split("@", 1)[0], None
            stage_name = f"cargo-build-{crate_name}"
            stage_block = f"FROM rust:${{RUST_RUST_VERSION}}-alpine AS {stage_name}\n"
            if arg_name is not None:
                stage_block += f"ARG {arg_name}\n"
            stage_block += (
                "RUN apk add --no-cache build-base musl-dev openssl-dev"
                + " openssl-libs-static pkgconfig bash perl\n"
                + f"RUN cargo install --force --locked --root /out {cargo_pkg}"
            )
            docker_from += [stage_block]
            docker_copy += [
                f"COPY --link --from={stage_name} /out/bin/{crate_name} /usr/bin/{crate_name}"
            ]
        if keep_rustup is True:
            rustup_cargo_cmd = " && ".join(rust_commands)
            cargo_install_command = (
                "RUN export RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo \\\n"
                + "    && curl https://sh.rustup.rs -sSf |"
                + " sh -s -- -y --profile minimal --default-toolchain ${RUST_RUST_VERSION} --no-modify-path \\\n"
                + '    && export PATH="${CARGO_HOME}/bin:${PATH}" \\\n'
                + f"    && {rustup_cargo_cmd} \\\n"
                + '    && for bin in "${CARGO_HOME}"/bin/*; do \\\n'
                + '         ln -sf "$bin" /usr/local/bin/"$(basename "$bin")"; \\\n'
                + "       done \\\n"
                # Sanitizer runtimes are only usable with nightly -Zsanitizer,
                # and the offline docs are never read in the image
                + '    && rm -rf "${CARGO_HOME}/registry" "${CARGO_HOME}/git" /root/.cache/sccache \\\n'
                + '       "${RUSTUP_HOME}"/toolchains/*/share/doc \\\n'
                + '       "${RUSTUP_HOME}"/toolchains/*/lib/rustlib/*/lib/librustc-*_rt.*san.a\n'
                + "ENV RUSTUP_HOME=/usr/local/rustup\n"
                + "ENV CARGO_HOME=/usr/local/cargo\n"
                + 'ENV PATH="/usr/local/cargo/bin:${PATH}"'
            )
    # Pin every standalone `FROM alpine:X.Y` build stage to the runtime image's
    # Alpine version (parsed from the python base image) so helper stages can never
    # drift from the base — single source of truth, and avoids musl ABI mismatches
    # between binaries compiled in a helper stage and the runtime they are copied into.
    if ALPINE_VERSION != "":
        docker_from = [
            re.sub(
                r"FROM alpine:\d+\.\d+(?:\.\d+)?",
                f"FROM alpine:{ALPINE_VERSION}",
                from_stage,
            )
            for from_stage in docker_from
        ]
    # Separate args used in FROM instructions from others
    all_from_instructions = "\n".join(list(dict.fromkeys(docker_from)))
    docker_arg_top = []
    docker_arg_main = []
    docker_arg_main_extra = []
    for docker_arg_item in docker_arg:
        match = re.match(
            r"(?:# renovate: .*\n)?ARG\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=?\s*",
            docker_arg_item,
        )
        arg_name = match.group(1)
        if arg_name in all_from_instructions:
            docker_arg_top += [docker_arg_item]
        else:
            docker_arg_main += [docker_arg_item]

        if docker_arg_item in docker_arg_top:
            docker_arg_main_extra += [f"ARG {arg_name}"]

    if len(docker_arg_main_extra) > 0:
        docker_arg_main_extra.insert(0, "")

        docker_arg_main += docker_arg_main_extra
    # Replace between tags in Dockerfile
    # Commands
    replace_in_file(
        dockerfile,
        "#FROM__START",
        "#FROM__END",
        "\n".join(list(dict.fromkeys(docker_from))),
    )
    replace_in_file(
        dockerfile,
        "#ARGTOP__START",
        "#ARGTOP__END",
        "\n".join(list(dict.fromkeys(docker_arg_top))),
    )
    replace_in_file(
        dockerfile,
        "#ARG__START",
        "#ARG__END",
        "\n".join(list(dict.fromkeys(docker_arg_main))),
    )
    replace_in_file(
        dockerfile,
        "#COPY__START",
        "#COPY__END",
        "\n".join(docker_copy),
    )
    replace_in_file(
        dockerfile,
        "#OTHER__START",
        "#OTHER__END",
        "\n".join(docker_other),
    )
    # apk packages
    apk_install_command = ""
    if len(apk_packages) > 0:
        apk_install_command = (
            "RUN apk -U --no-cache upgrade"
            + " \\\n    && apk add --no-cache \\\n                "
            + " \\\n                ".join(list(dict.fromkeys(apk_packages)))
            + " \\\n    && git config --global core.autocrlf true"
        )
    replace_in_file(dockerfile, "#APK__START", "#APK__END", apk_install_command)
    replace_in_file(dockerfile, "#CARGO__START", "#CARGO__END", cargo_install_command)
    # NPM packages
    npm_install_command = ""
    if len(npm_packages) > 0:
        npm_install_command = (
            "WORKDIR /node-deps\n"
            + "RUN npm config set prefix /usr/local \\\n"
            + "    && npm --no-cache install --ignore-scripts --omit=dev \\\n                "
            + " \\\n                ".join(list(dict.fromkeys(npm_packages)))
            + " && \\\n"
            #    + '       echo "Fixing audit issues with npm…" \\\n'
            #    + "    && npm audit fix --audit-level=critical || true \\\n" # Deactivated for now
            + '    echo "Cleaning npm cache…" \\\n'
            + "    && (npm cache clean --force || true) \\\n"
            # No inline "#" comment in this RUN: once Docker joins the continued
            # lines, it would comment out every following command (it disabled
            # this whole cleanup until now)
            # chown: fix for https://github.com/npm/cli/issues/5900
            + '    && echo "Changing owner of node_modules files…" \\\n'
            + '    && chown -R "$(id -u)":"$(id -g)" node_modules \\\n'
            + '    && echo "Removing extra node_module files…" \\\n'
            + f"    && {NPM_UNUSED_FILES_CLEANUP_COMMAND.format(path='./node_modules')} \\\n"
            + "    && rm -rf /root/.npm\n"
            + "WORKDIR /\n"
        )
    replace_in_file(dockerfile, "#NPM__START", "#NPM__END", npm_install_command)
    # Compilation toolchain available only while pip/gem installs may build
    # native extensions, then removed within the same RUN so it never weighs
    # in the final image layers
    build_deps_add = (
        "apk add --no-cache --virtual .ml-build-deps "
        + " ".join(list(dict.fromkeys(apk_build_packages)))
        + " && \\\n    "
    )
    build_deps_del = " \\\n    && apk del .ml-build-deps"
    # Python pip packages
    pip_install_command = ""
    if len(pip_packages) > 0:
        pip_install_command = (
            "RUN "
            + build_deps_add
            + "uv pip install --no-cache --system pip==${PIP_PIP_VERSION} &&"
            + " uv pip install --no-cache --system \\\n          '"
            + "' \\\n          '".join(list(dict.fromkeys(pip_packages)))
            + "' && \\\n"
            + r"find . \( -type f \( -iname \*.pyc -o -iname \*.pyo \) -o -type d -iname __pycache__ \) -delete"
            + " \\\n    && "
            + "rm -rf /root/.cache"
            + build_deps_del
        )
    replace_in_file(dockerfile, "#PIP__START", "#PIP__END", pip_install_command)
    # Python packages in venv: one chained RUN. A single-RUN chain keeps
    # layer count low (less cache export overhead per build); cache locality
    # for one-linter-version-bumps was a net loss once the per-layer GHA
    # cache I/O was measured.
    # Venv installs go through the uv cache with hardlink mode so identical
    # wheels (setuptools, shared deps like black/mypy) are stored once across
    # all venvs; the cache dir is removed at the end of the RUN but hardlinked
    # files keep living in the venvs.
    pipenv_install_command = ""
    if len(pipvenv_packages.items()) > 0:
        pipenv_install_command = (
            "RUN " + build_deps_add + "export UV_LINK_MODE=hardlink \\\n"
            "    && uv pip install --system --no-cache "
            "pip==${PIP_PIP_VERSION} virtualenv==${PIP_VIRTUALENV_VERSION} \\\n"
        )
        env_path_command = 'ENV PATH="${PATH}"'
        venv_install_segments = []
        for pip_linter, pip_linter_packages in pipvenv_packages.items():
            venv_install_segments.append(
                f'    && uv venv --seed --no-project --no-managed-python "/venvs/{pip_linter}" \\\n'
                + f'    && VIRTUAL_ENV="/venvs/{pip_linter}" uv pip install '
                + (" ".join(pip_linter_packages))
                + " \\\n"
                + f'    && VIRTUAL_ENV="/venvs/{pip_linter}" uv pip install --upgrade '
                + '"wheel>=0.46.2" "setuptools>=75.8.0" \\\n'
                + f'    && VIRTUAL_ENV="/venvs/{pip_linter}" rm -rf '
                + f"/venvs/{pip_linter}/lib/python3*/site-packages/setuptools/_vendor/wheel* \\\n"
            )
            env_path_command += f":/venvs/{pip_linter}/bin"
        pipenv_install_command += "".join(venv_install_segments)
        pipenv_install_command += (
            "    && find /venvs "
            + r"\( -type f \( -iname \*.pyc -o -iname \*.pyo \) -o -type d -iname __pycache__ \) -delete"
            + " \\\n    && rm -rf /root/.cache"
            + build_deps_del
            + "\n"
        )
        pipenv_install_command += env_path_command
    replace_in_file(
        dockerfile, "#PIPVENV__START", "#PIPVENV__END", pipenv_install_command
    )

    # Ruby gem packages
    gem_install_command = ""
    if len(gem_packages) > 0:
        gem_install_command = (
            "RUN "
            + build_deps_add
            + "echo 'gem: --no-document' >> ~/.gemrc && \\\n"
            + "    gem install \\\n          "
            + " \\\n          ".join(list(dict.fromkeys(gem_packages)))
            + build_deps_del
        )
    replace_in_file(dockerfile, "#GEM__START", "#GEM__END", gem_install_command)
    flavor_env = f"ENV MEGALINTER_FLAVOR={flavor}"
    replace_in_file(dockerfile, "#FLAVOR__START", "#FLAVOR__END", flavor_env)
    replace_in_file(
        dockerfile,
        "#EXTRA_DOCKERFILE_LINES__START",
        "#EXTRA_DOCKERFILE_LINES__END",
        "\n".join(extra_lines),
    )


def match_flavor(item, flavor, flavor_info):
    is_strict = "strict" in flavor_info and flavor_info["strict"] is True
    if "disabled" in item and item["disabled"] is True:
        return
    if (
        "descriptor_flavors_exclude" in item
        and flavor in item["descriptor_flavors_exclude"]
    ):
        return False
    # Flavor all
    elif flavor == "all":
        return True
    # Formatter flavor
    elif flavor == "formatters":
        if "is_formatter" in item and item["is_formatter"] is True:
            return True
        elif (
            "descriptor_flavors" in item
            and flavor in item["descriptor_flavors"]
            and "linter_name" not in item
        ):
            return True
        else:
            return False
    # Custom flavor
    elif flavor == "CUSTOM":
        descriptors, linters_by_type = list_descriptors_for_build()
        # Item is a linter: check if present in the flavor
        if "linter_name" in item and item["name"] in flavor_info["linters"]:
            return True
        # Item is a descriptor and it contains one of the linters included in the flavor info
        if "linters" in item:
            for descriptor in descriptors:
                if item["descriptor_id"] == descriptor["descriptor_id"]:
                    descriptor_linters = descriptor["linter_instances"]
                    for descriptor_linter in descriptor_linters:
                        if descriptor_linter.name in flavor_info["linters"]:
                            return True
    # Other flavors
    elif "descriptor_flavors" in item:
        if flavor in item["descriptor_flavors"] or (
            "all_flavors" in item["descriptor_flavors"]
            and not flavor.endswith("_light")
            and "cupcake" not in flavor
            and not is_strict
        ):
            return True
    return False


# Automatically generate Dockerfile for standalone linters
def generate_linter_dockerfiles():
    # Remove all the contents of LINTERS_DIR beforehand so that the result is deterministic
    if DELETE_DOCKERFILES is True:
        shutil.rmtree(os.path.realpath(LINTERS_DIR))
    # Browse descriptors
    linters_md = "# Standalone linter docker images\n\n"
    # Docker Hub (disabled): add the column "Size"
    linters_md += "| Linter key | Docker image |\n"
    linters_md += "| :----------| :----------- |\n"
    descriptor_files = megalinter.linter_factory.list_descriptor_files()
    active_linter_list_lower = []
    active_linter_list_lower_arm = []
    for descriptor_file in descriptor_files:
        descriptor_items = []
        descriptor = megalinter.linter_factory.build_descriptor_info(descriptor_file)
        if "install" in descriptor:
            descriptor_items += [descriptor]
        descriptor_linters = megalinter.linter_factory.build_descriptor_linters(
            descriptor_file, {"request_id": "build"}
        )
        # Browse descriptor linters
        for linter in descriptor_linters:
            # Skip disabled linters: they are already excluded from flavor and
            # main Dockerfiles via match_flavor(), and their per-linter image
            # is excluded from linters_matrix.json below — so the Dockerfile
            # is dead code on disk and only confuses contributors.
            if hasattr(linter, "disabled") and linter.disabled is True:
                continue
            validate_common_linter_errors(linter)
            # Unique linter dockerfile
            linter_lower_name = linter.name.lower()
            dockerfile = f"{LINTERS_DIR}/{linter_lower_name}/Dockerfile"
            if not os.path.isdir(os.path.dirname(dockerfile)):
                os.makedirs(os.path.dirname(dockerfile), exist_ok=True)
            descriptor_and_linter = descriptor_items + [vars(linter)]
            copyfile(f"{REPO_HOME}/Dockerfile", dockerfile)
            extra_lines = [
                f"ENV ENABLE_LINTERS={linter.name} \\",
                "    FLAVOR_SUGGESTIONS=false \\",
                "    NATIVE_SUGGESTIONS=false \\",
                f"    SINGLE_LINTER={linter.name} \\",
                "    PRINT_ALPACA=false \\",
                "    LOG_FILE=none \\",
                "    SARIF_REPORTER=true \\",
                "    TEXT_REPORTER=false \\",
                "    UPDATED_SOURCES_REPORTER=false \\",
                "    GITHUB_STATUS_REPORTER=false \\",
                "    GITHUB_COMMENT_REPORTER=false \\",
                "    EMAIL_REPORTER=false \\",
                "    API_REPORTER=false \\",
                "    FILEIO_REPORTER=false \\",
                "    CONFIG_REPORTER=false \\",
                "    SARIF_TO_HUMAN=false" "",
                # "EXPOSE 80",
                "RUN mkdir /tmp/docker_ssh && mkdir /usr/bin/megalinter-sh",
                "EXPOSE 22",
                "COPY entrypoint.sh /entrypoint.sh",
                "COPY sh /usr/bin/megalinter-sh",
                "COPY sh/megalinter_exec.sh /usr/bin/megalinter_exec.sh",
                "COPY sh/setup-runtime-user.sh /usr/bin/setup-runtime-user.sh",
                "COPY sh/motd /etc/motd",
                'RUN find /usr/bin/megalinter-sh/ -type f -iname "*.sh" -exec chmod +x {} \\; && \\',
                "    chmod +x entrypoint.sh && \\",
                "    chmod +x /usr/bin/megalinter_exec.sh && \\",
                "    chmod u+x /usr/bin/setup-runtime-user.sh && \\",
                "    printf '%s\\\\n' \\",
                "      '#!/usr/bin/env sh' \\",
                "      'exec python -I -m megalinter.run \"$@\"' \\",
                "      > /usr/local/bin/megalinter && \\",
                "    chmod u+x /usr/local/bin/megalinter && \\",
                "    ln -sf /usr/bin/megalinter_exec.sh /usr/local/bin/megalinter_exec",
                # PYTHONDONTWRITEBYTECODE avoids a ~45MB __pycache__ layer;
                # bytecode is regenerated in the container writable layer at runtime
                "RUN export PYTHONDONTWRITEBYTECODE=1 && "
                'export STANDALONE_LINTER_VERSION="$(python -m megalinter.run --input /tmp --linterversion)" && \\',
                "    echo $STANDALONE_LINTER_VERSION",
                # "    echo $STANDALONE_LINTER_VERSION >> ~/.bashrc && source ~/.bashrc",
                'ENTRYPOINT ["/bin/bash", "/entrypoint.sh"]',
            ]
            build_dockerfile(dockerfile, descriptor_and_linter, "none", extra_lines)
            docker_image = (
                f"{ML_DOCKER_IMAGE_WITH_HOST}-only-{linter_lower_name}:{VERSION_V}"
            )
            # Docker Hub (disabled): add {docker_image_badge} in the column "Size"
            # docker_image_badge = (
            #     f"![Docker Image Size (tag)]({BASE_SHIELD_IMAGE_LINK}/"
            #     f"{ML_DOCKER_IMAGE}-only-{linter_lower_name}/{VERSION_V})"
            # )
            linters_md += f"| {linter.name} | {docker_image} |\n"
            if not (hasattr(linter, "disabled") and linter.disabled is True):
                active_linter_list_lower += [linter_lower_name]

                if (
                    hasattr(linter, "supported_platforms")
                    and "platform" in linter.supported_platforms
                    and "linux/arm64" in linter.supported_platforms["platform"]
                ):
                    active_linter_list_lower_arm += [linter_lower_name]

    # Write linter_list_lower in .automation/generated/linters_matrix.json
    linters_matrix_file = f"{REPO_HOME}/.automation/generated/linters_matrix.json"
    with open(linters_matrix_file, "w", encoding="utf-8") as file:
        json.dump(
            {
                "linux/amd64": active_linter_list_lower,
                "linux/arm64": active_linter_list_lower_arm,
            },
            file,
            indent=2,
            sort_keys=True,
        )
        file.write("\n")
        logging.info(f"Updated {linters_matrix_file}")

    # Write MD file
    Path(f"{REPO_HOME}/docs/standalone-linters.md").write_text(
        linters_md + "\n", encoding="utf-8"
    )


# Generate .automation/generated/linters_ci_map.json: the source files that impact
# each standalone linter image, read by .automation/select_linters_matrix.py to
# test in pull requests only the linter images that a change can affect, and the
# variables that activate each linter, read by the workflows that test these images
def generate_linters_ci_map():
    with open(
        f"{REPO_HOME}/.automation/generated/linters_matrix.json", encoding="utf-8"
    ) as file:
        matrix_linters = set(json.load(file)["linux/amd64"])
    descriptor_files_map = {}
    shared_files_map = {}
    class_files_map = {}
    test_folders_map = {}
    config_files_map = {}
    activation_variables_map = {}

    def add(mapping, key, linter_key):
        mapping.setdefault(key, [])
        if linter_key not in mapping[key]:
            mapping[key].append(linter_key)

    for descriptor_file in megalinter.linter_factory.list_descriptor_files():
        # Repository path, also when build.py runs in the MegaLinter image, where the
        # descriptors are read from /megalinter-descriptors, outside the repository
        descriptor_path = f"megalinter/descriptors/{os.path.basename(descriptor_file)}"
        with open(descriptor_file, encoding="utf-8") as file:
            raw_linters = yaml.load(file, Loader=DESCRIPTOR_YAML_LOADER).get(
                "linters", []
            )
        linters = megalinter.linter_factory.build_descriptor_linters(
            descriptor_file, {"request_id": "build"}
        )
        for raw_linter, linter in zip(raw_linters, linters, strict=True):
            linter_key = linter.name.lower()
            if linter_key not in matrix_linters:
                continue
            add(descriptor_files_map, descriptor_path, linter_key)
            if "extends" in raw_linter:
                shared_file = (
                    "megalinter/descriptors/shared/"
                    f"{raw_linter['extends']}.megalinter-linter.yml"
                )
                add(shared_files_map, shared_file, linter_key)
            # Every class of megalinter/linters the linter inherits from
            for linter_class in type(linter).__mro__:
                if linter_class.__module__.startswith("megalinter.linters."):
                    module_name = linter_class.__module__.split(".")[-1]
                    add(
                        class_files_map,
                        f"megalinter/linters/{module_name}.py",
                        linter_key,
                    )
            add(test_folders_map, linter.test_folder, linter_key)
            # The CI jobs give a secret only to the linters that it activates
            for rule in linter.activation_rules:
                if rule["type"] == "variable_is_set":
                    add(activation_variables_map, linter_key, rule["variable"])
            for file_name in [linter.config_file_name, linter.ignore_file_name]:
                if file_name is not None and file_name != "LINTER_DEFAULT":
                    add(config_files_map, file_name, linter_key)

    with open(f"{REPO_HOME}/.automation/ci-core-linters.yml", encoding="utf-8") as file:
        core_subset = [item["key"] for item in yaml.safe_load(file)["linters"]]
    unknown_core_linters = [key for key in core_subset if key not in matrix_linters]
    assert not unknown_core_linters, (
        ".automation/ci-core-linters.yml lists linters missing from "
        f"linters_matrix.json: {unknown_core_linters}"
    )

    def sorted_map(mapping):
        return {key: sorted(mapping[key]) for key in sorted(mapping)}

    linters_ci_map_file = f"{REPO_HOME}/.automation/generated/linters_ci_map.json"
    with open(linters_ci_map_file, "w", encoding="utf-8", newline="\n") as file:
        json.dump(
            {
                "activation_variables": sorted_map(activation_variables_map),
                "class_files": sorted_map(class_files_map),
                "config_files": sorted_map(config_files_map),
                "core_subset": sorted(core_subset),
                "descriptor_files": sorted_map(descriptor_files_map),
                "shared_files": sorted_map(shared_files_map),
                "test_folders": sorted_map(test_folders_map),
            },
            file,
            indent=2,
        )
        file.write("\n")
    logging.info(f"Updated {linters_ci_map_file}")


# Automatically generate a test class for each linter class
# This could be done dynamically at runtime, but having a physical class is easier for developers in IDEs
def generate_linter_test_classes():
    test_linters_root = f"{REPO_HOME}/megalinter/tests/test_megalinter/linters"

    if DELETE_TEST_CLASSES is True:
        # Remove all the contents of test_linters_root beforehand so that the result is deterministic
        shutil.rmtree(os.path.realpath(test_linters_root))
        os.makedirs(os.path.realpath(test_linters_root))

    linters = megalinter.linter_factory.list_all_linters(({"request_id": "build"}))
    for linter in linters:
        if linter.name is not None:
            linter_name = linter.name
        else:
            lang_lower = linter.descriptor_id.lower()
            linter_name = f"{lang_lower}_{linter.linter_name}"

        linter_name_lower = linter_name.lower().replace("-", "_")
        test_class_code = f"""# !/usr/bin/env python3
\"\"\"
Unit tests for {linter.descriptor_id} linter {linter.linter_name}
This class has been automatically {'@'}generated by .automation/build.py, please don't update it manually
\"\"\"

from unittest import TestCase

from megalinter.tests.test_megalinter.LinterTestRoot import LinterTestRoot


class {linter_name_lower}_test(TestCase, LinterTestRoot):
    descriptor_id = "{linter.descriptor_id}"
    linter_name = "{linter.linter_name}"
"""
        test_class_file_name = f"{test_linters_root}/{linter_name_lower}_test.py"
        if not os.path.isfile(test_class_file_name):
            file = open(
                test_class_file_name,
                "w",
                encoding="utf-8",
            )
            file.write(test_class_code)
            file.close()
            logging.info("Updated " + file.name)


def list_descriptors_for_build():
    global DESCRIPTORS_FOR_BUILD_CACHE
    if DESCRIPTORS_FOR_BUILD_CACHE is not None:
        return DESCRIPTORS_FOR_BUILD_CACHE
    descriptor_files = megalinter.linter_factory.list_descriptor_files()
    linters_by_type = {"language": [], "format": [], "tooling_format": [], "other": []}
    descriptors = []
    for descriptor_file in descriptor_files:
        descriptor = megalinter.linter_factory.build_descriptor_info(descriptor_file)
        descriptor_linters = megalinter.linter_factory.build_descriptor_linters(
            descriptor_file, {"request_id": "build"}
        )
        descriptor["linter_instances"] = descriptor_linters
        descriptors += [descriptor]
        linters_by_type[descriptor_linters[0].descriptor_type] += descriptor_linters
    DESCRIPTORS_FOR_BUILD_CACHE = descriptors, linters_by_type
    return descriptors, linters_by_type


# Automatically generate README linters table and a MD file for each linter
def generate_documentation():
    descriptors, linters_by_type = list_descriptors_for_build()
    # Build descriptors documentation
    for descriptor in descriptors:
        generate_descriptor_documentation(descriptor)
    # Build the linters tables and the linters documentation
    linters_tables_md = []
    process_type(linters_by_type, "language", "Languages", linters_tables_md)
    process_type(linters_by_type, "format", "Formats", linters_tables_md)
    process_type(
        linters_by_type, "tooling_format", "Tooling formats", linters_tables_md
    )
    process_type(linters_by_type, "other", "Other", linters_tables_md)
    linters_tables_md_str = "\n".join(linters_tables_md)
    logging.info("Generated Linters table:\n" + linters_tables_md_str)
    replace_in_doc_page(
        "supported-linters",
        "linters-table",
        re.sub(r"^###", "##", linters_tables_md_str, flags=re.MULTILINE),
    )
    replace_in_file(
        f"{REPO_HOME}/mega-linter-runner/README.md",
        "<!-- linters-table-start -->",
        "<!-- linters-table-end -->",
        linters_tables_md_str,
    )
    update_welcome_phrase(linters_by_type)
    generate_home_page(linters_by_type)
    # Build & Update flavors table
    flavors_table_md = build_flavors_md_table()
    flavors_table_md_str = "\n".join(flavors_table_md)
    logging.info("Generated Flavors table for README:\n" + flavors_table_md_str)
    replace_in_doc_page("flavors", "flavors-table", flavors_table_md_str)

    # Build & Update plugins tables, and the page of each plugin
    replace_in_doc_page(
        "plugins", "plugins-table", "\n".join(build_plugins_md_tables())
    )
    replace_in_file(
        f"{REPO_HOME}/README.md",
        "<!-- plugins-table-start -->",
        "<!-- plugins-table-end -->",
        "\n".join(build_plugins_md_tables(compact=True)),
    )
    generate_plugins_documentation()

    # Generate flavors individual documentations
    flavors = megalinter.flavor_factory.get_all_flavors()
    for flavor, flavor_info in flavors.items():
        generate_flavor_documentation(flavor, flavor_info, linters_tables_md)
    finalize_doc_build()


# Generate a MD page for a descriptor (language, format, tooling_format)
def generate_descriptor_documentation(descriptor):
    descriptor_file = f"{descriptor.get('descriptor_id').lower()}.yml"
    descriptor_url = f"{URL_ROOT}/megalinter/descriptors/{descriptor_file}"
    linter_names = [
        linter.get("linter_name") for linter in descriptor.get("linters", [])
    ]
    is_are = "is" if len(linter_names) == 1 else "are"
    descriptor_md = [
        "---",
        f"title: {descriptor.get('descriptor_id')} linters in MegaLinter",
        f"description: {', '.join(linter_names)} {is_are} available to analyze "
        f"{descriptor.get('descriptor_id')} files in MegaLinter",
        "---",
        "<!-- markdownlint-disable MD003 MD020 MD033 MD041 -->",
        f"<!-- {'@'}generated by .automation/build.py, please don't update manually -->",
        f"<!-- Instead, update descriptor file at {descriptor_url} -->",
    ]
    # Title
    descriptor_md += [
        f"# {descriptor.get('descriptor_label', descriptor.get('descriptor_id')).replace('#', '\\#')}",
        "",
    ]
    # List of linters
    lang_lower = descriptor.get("descriptor_id").lower()
    descriptor_md += [
        "## Linters",
        "",
        "| Linter | Additional |",
        "| ------ | ---------- |",
    ]
    for linter in descriptor.get("linters", []):
        linter_name_lower = linter.get("linter_name").lower().replace("-", "_")
        linter_doc_url = f"{lang_lower}_{linter_name_lower}.md"
        badges = get_badges(linter)
        md_extra = " ".join(badges)
        linter_key = linter.get("name", "")
        if linter_key == "":
            linter_key = (
                descriptor.get("descriptor_id")
                + "_"
                + linter.get("linter_name").upper().replace("-", "_")
            )
        descriptor_md += [
            f"| [**{linter.get('linter_name')}**]({doc_url(linter_doc_url)})<br/>"
            f"[_{linter_key}_]({doc_url(linter_doc_url)}) "
            f"| {md_extra} |"
        ]

    # Criteria used by the descriptor to identify files to lint
    descriptor_md += ["", "## Linted files", ""]
    if len(descriptor.get("active_only_if_file_found", [])) > 0:
        descriptor_md += [
            f"- Activated only if at least one of these files is found:"
            f" `{', '.join(descriptor.get('active_only_if_file_found'))}`"
        ]
    if len(descriptor.get("file_extensions", [])) > 0:
        descriptor_md += ["- File extensions:"]
        for file_extension in descriptor.get("file_extensions"):
            descriptor_md += [f"  - `{file_extension}`"]
        descriptor_md += [""]
    if len(descriptor.get("file_names_regex", [])) > 0:
        descriptor_md += ["- File names:"]
        for file_name in descriptor.get("file_names_regex"):
            descriptor_md += [f"  - `{file_name}`"]
        descriptor_md += [""]
    if len(descriptor.get("file_contains_regex", [])) > 0:
        descriptor_md += ["- Detected file content:"]
        for file_contains_expr in descriptor.get("file_contains_regex"):
            descriptor_md += [f"  - `{file_contains_expr}`"]
        descriptor_md += [""]
    # Mega-linter variables
    descriptor_md += [
        "## Configuration in MegaLinter",
        "",
        "| Variable | Description | Default value |",
        "| ----------------- | -------------- | -------------- |",
    ]
    descriptor_md += [
        f"| {descriptor.get('descriptor_id')}_PRE_COMMANDS | List of bash commands to run before the linters | None |",
        f"| {descriptor.get('descriptor_id')}_POST_COMMANDS | List of bash commands to run after the linters | None |",
        f"| {descriptor.get('descriptor_id')}_FILTER_REGEX_INCLUDE | Custom regex including filter |  |",
        f"| {descriptor.get('descriptor_id')}_FILTER_REGEX_EXCLUDE | Custom regex excluding filter |  |",
        "",
    ]
    add_in_config_schema_file(
        [
            [
                f"{descriptor.get('descriptor_id')}_PRE_COMMANDS",
                {
                    "description": (
                        f"{descriptor.get('descriptor_id')}: "
                        "List of bash commands to run before the linters"
                    ),
                    "type": "array",
                    "title": f"Pre commands for {descriptor.get('descriptor_id')} descriptor",
                    "examples": [
                        [
                            {
                                "command": "composer install",
                                "continue_if_failed": False,
                                "cwd": "workspace",
                            }
                        ]
                    ],
                    "items": {"$ref": "#/definitions/command_info"},
                },
            ],
            [
                f"{descriptor.get('descriptor_id')}_POST_COMMANDS",
                {
                    "description": f"{descriptor.get('descriptor_id')}: List of bash commands to run after the linters",
                    "type": "array",
                    "title": f"Post commands for {descriptor.get('descriptor_id')} descriptor",
                    "examples": [
                        [
                            {
                                "command": "npm run test",
                                "continue_if_failed": False,
                                "cwd": "workspace",
                            }
                        ]
                    ],
                    "items": {"$ref": "#/definitions/command_info"},
                },
            ],
            [
                f"{descriptor.get('descriptor_id')}_FILTER_REGEX_INCLUDE",
                {
                    "description": (
                        f"{descriptor.get('descriptor_id')}: "
                        "Custom regex including filter: only files matching this regex will be linted"
                    ),
                    "type": ["string", "array"],
                    "items": {"type": "string"},
                    "title": f"Including regex filter for {descriptor.get('descriptor_id')} descriptor",
                    "x-doc-key": "config-filtering",
                },
            ],
            [
                f"{descriptor.get('descriptor_id')}_FILTER_REGEX_EXCLUDE",
                {
                    "description": (
                        f"{descriptor.get('descriptor_id')}: "
                        "Custom regex excluding filter: files matching this regex will NOT be linted"
                    ),
                    "type": ["string", "array"],
                    "items": {"type": "string"},
                    "title": f"Excluding regex filter for {descriptor.get('descriptor_id')} descriptor",
                    "x-doc-key": "config-filtering",
                },
            ],
        ]
    )
    # Add install info
    if descriptor.get("install", None) is not None:
        descriptor_md += ["", "## Behind the scenes"]
        descriptor_md += ["", "### Installation", ""]
        descriptor_md += get_install_md(descriptor)
    # Write MD file
    file = Path(f"{REPO_HOME}/docs/descriptors/{lang_lower}.md")
    file.write_text("\n".join(descriptor_md) + "\n", encoding="utf-8")
    logging.info("Updated " + file.name)


def generate_flavor_documentation(flavor_id, flavor, linters_tables_md):
    flavor_github_action = f"{ML_REPO}/flavors/{flavor_id}@{VERSION_V}"
    flavor_docker_image = f"{ML_DOCKER_IMAGE_WITH_HOST}-{flavor_id}:{VERSION_V}"
    # Docker Hub (disabled)
    # flavor_docker_image_dockerhub = (
    #     f"docker.io/{ML_DOCKER_IMAGE}-{flavor_id}:{VERSION_V}"
    # )
    # docker_image_badge = (
    #     f"![Docker Image Size (tag)]({BASE_SHIELD_IMAGE_LINK}/"
    #     f"{ML_DOCKER_IMAGE}-{flavor_id}/{VERSION_V})"
    # )
    # docker_pulls_badge = (
    #     f"![Docker Pulls]({BASE_SHIELD_COUNT_LINK}/{ML_DOCKER_IMAGE}-{flavor_id})"
    # )
    flavor_doc_md = [
        "---",
        f"title: {flavor_id} flavor in MegaLinter",
        f"description: {flavor_id} flavor is an optimized MegaLinter with "
        f"only linters related to {flavor_id} projects",
        "---",
        f"# {flavor_id} MegaLinter Flavor",
        "",
        # docker_image_badge,
        # docker_pulls_badge,
        # "",
        "## Description",
        "",
        flavor["label"],
        "",
        "## Usage",
        "",
        f"- [GitHub Action]({MKDOCS_URL_ROOT}/install-github/): **{flavor_github_action}**",
        "",
        "- Docker images:",
        "",
        f"  - GitHub Packages: **{flavor_docker_image}**",
        # f"  - Docker Hub: **{flavor_docker_image_dockerhub}**",
        "",
        f"- [mega-linter-runner]({MKDOCS_URL_ROOT}/mega-linter-runner/): `mega-linter-runner --flavor {flavor_id}`",
        "",
        "## Embedded linters",
        "",
    ]
    filtered_table_md = []
    for line in linters_tables_md:
        if "<!-- linter-icon -->" in line:
            match = False
            for linter_name in flavor["linters"]:
                if f"{linter_name}" in line:
                    match = True
                    break
            if match is False:
                continue
        line = (
            line.replace(DOCS_URL_DESCRIPTORS_ROOT, MKDOCS_URL_ROOT + "/descriptors")
            .replace(".md#readme", "/")
            .replace(".md", "/")
        )
        filtered_table_md += [line]
    flavor_doc_md += filtered_table_md
    # Write MD file
    flavor_doc_file = f"{REPO_HOME}/docs/flavors/{flavor_id}.md"
    Path(flavor_doc_file).write_text("\n".join(flavor_doc_md) + "\n", encoding="utf-8")
    logging.info("Updated " + flavor_doc_file)


def dump_as_json(value: Any, empty_value: str) -> str:
    if not value:
        return empty_value
    # Convert any value to string with JSON
    # Don't indent since markdown table supports single line only
    result = json.dumps(value, indent=None, sort_keys=True)
    return f"`{result}`"


# Build a MD table for a type of linter (language, format, tooling_format), and a MD file for each linter
def process_type(linters_by_type, type1, type_label, linters_tables_md):
    col_header = (
        "Language"
        if type1 == "language"
        else (
            "Format"
            if type1 == "format"
            else (
                "Tooling format"
                if type1 == "tooling_format"
                else "Code quality checker"
            )
        )
    )
    linters_tables_md += [
        f"### {type_label}",
        "",
        f"| <!-- --> | {col_header} | Linter | Additional  |",
        "| :---: | ----------------- | -------------- | :-----:  |",
    ]
    descriptor_linters = linters_by_type[type1]
    for linter in descriptor_linters:
        lang_lower, linter_name_lower, descriptor_label = get_linter_base_info(linter)
        if os.path.isfile(REPO_ICONS + "/" + linter.descriptor_id.lower() + ".ico"):
            icon_html = icon(
                f"{DOCS_URL_RAW_ROOT}/assets/icons/{linter.descriptor_id.lower()}.ico",
                "",
                "",
                descriptor_label,
                32,
            )
        elif os.path.isfile(REPO_ICONS + "/default.ico"):
            icon_html = icon(
                f"{DOCS_URL_RAW_ROOT}/assets/icons/default.ico",
                "",
                "",
                descriptor_label,
                32,
            )
        else:
            icon_html = "<!-- -->"
        descriptor_url = doc_url(f"{DOCS_URL_DESCRIPTORS_ROOT}/{lang_lower}.md")
        descriptor_id_cell = f"[{descriptor_label}]({descriptor_url})"
        # Build extra badges
        badges = get_badges(linter)
        md_extra = " ".join(badges)
        # Build doc URL
        linter_doc_url = (
            f"{DOCS_URL_DESCRIPTORS_ROOT}/{lang_lower}_{linter_name_lower}.md"
        )
        # Build md table line (strike through the name when the linter is disabled)
        linter_name_cell = strikethrough_if_disabled(
            linter,
            f"[**{linter.linter_name}**]({doc_url(linter_doc_url)})<br/>"
            f"[_{linter.name}_]({doc_url(linter_doc_url)})",
        )
        linters_tables_md += [
            f"| {icon_html} <!-- linter-icon --> | "
            f"{descriptor_id_cell} | "
            f"{linter_name_cell} | "
            f"{md_extra} |"
        ]
        # Build individual linter doc
        linter_doc_md = [
            "---",
            f"title: {linter.linter_name} configuration in MegaLinter",
            f"description: How to use {linter.linter_name} (configure, "
            "ignore files, ignore errors, help & version documentations)"
            f" to analyze {linter.descriptor_id} files",
            "---",
            "<!-- markdownlint-disable MD033 MD041 MD046 -->",
            f"<!-- {'@'}generated by .automation/build.py, please don't update manually -->",
        ]
        linter_doc_md += build_linter_doc_body(linter)

        # Write md file
        file = Path(f"{REPO_HOME}/docs/descriptors/{lang_lower}_{linter_name_lower}.md")
        file.write_text("\n".join(linter_doc_md) + "\n", encoding="utf-8")
        logging.info("Updated " + file.name)
    linters_tables_md += [""]
    return linters_tables_md


# Body of the documentation page of a linter, after its front matter. For a linter of a community
# plugin (plugin = {"audit": {...}}), the configuration JSON schema is not updated,
# and the sections built from MegaLinter files (version, help, flavors, default configuration and
# ignore files, test logs, installation in the MegaLinter images) are replaced or skipped
def build_linter_doc_body(linter, plugin=None):
    is_plugin = plugin is not None

    def add_schema(variables):
        if not is_plugin:
            add_in_config_schema_file(variables)

    def remove_schema(names):
        if not is_plugin:
            remove_in_config_schema_file(names)

    individual_badges = get_badges(
        linter,
        show_last_release=True,
        show_last_commit=True,
        show_commits_activity=True,
        show_contributors=True,
        show_downgraded_version=True,
    )
    md_individual_extra = " ".join(individual_badges)
    linter_doc_md = []
    # Header image as title
    if (
        hasattr(linter, "linter_banner_image_url")
        and linter.linter_banner_image_url is not None
    ):
        linter_doc_md += [
            banner_link(
                linter.linter_banner_image_url,
                linter.linter_name,
                doc_url(linter.linter_url),
                "Visit linter Web Site",
                "center",
                150,
            ),
            "\n" + md_individual_extra,
        ]
    # Text + image as title
    elif hasattr(linter, "linter_image_url") and linter.linter_image_url is not None:
        linter_doc_md += [
            "# "
            + logo_link(
                linter.linter_image_url,
                linter.linter_name,
                linter.linter_url,
                "Visit linter Web Site",
                100,
            )
            + linter.linter_name
            + "\n"
            + md_individual_extra
        ]
    # Text as title
    elif md_individual_extra == "":
        linter_doc_md += [f"# {linter.linter_name}"]
    else:
        linter_doc_md += [f"# {linter.linter_name}\n{md_individual_extra}"]

    # Indicate that a linter is deprecated in this version
    title_prefix = ""
    if hasattr(linter, "deprecated") and linter.deprecated is True:
        title_prefix = "(deprecated) "
        linter_doc_md += [""]
        linter_doc_md += ["> This linter has been deprecated.", ">"]

        if hasattr(linter, "deprecated_description") and linter.deprecated_description:
            linter_doc_md += [
                "> ".join(
                    ("> " + linter.deprecated_description.lstrip()).splitlines(True)
                ),
                ">",
            ]

        linter_doc_md += [
            f"> You should disable {linter.linter_name} by adding it in DISABLE_LINTERS property.",
            ">",
            "> It will be maintained at least until the next major release.",
        ]

    # Indicate that a linter is disabled in this version
    if hasattr(linter, "disabled") and linter.disabled is True:
        linter_doc_md += [""]
        linter_doc_md += ["_This linter has been disabled in this version_"]
        if hasattr(linter, "disabled_reason") and linter.disabled_reason:
            linter_doc_md += [""]
            linter_doc_md += [f"_Disabled reason: {linter.disabled_reason}_"]

    # Linter text , if defined in YML descriptor
    if hasattr(linter, "linter_text") and linter.linter_text:
        linter_doc_md += [""]
        linter_doc_md += linter.linter_text.splitlines()

    # How to fix its errors with a coding agent (community plugins have no fix guide)
    if not is_plugin and getattr(linter, "disabled", False) is not True:
        linter_doc_md += [""] + build_agent_fix_md(linter)

    # Linter-specific configuration
    linter_doc_md += ["", f"## {linter.linter_name} documentation", ""]
    # Linter URL & version
    with open(VERSIONS_FILE, "r", encoding="utf-8") as json_file:
        linter_versions = json.load(json_file)
        if (
            not is_plugin
            and linter.linter_name in linter_versions
            and linter_versions[linter.linter_name] != "0.0.0"
        ):
            linter_doc_md += [
                f"- Version in MegaLinter: **{linter_versions[linter.linter_name]}**"
            ]
    linter_doc_md += [
        f"- Visit [Official Web Site]({doc_url(linter.linter_url)}){{target=_blank}}",
    ]
    # Rules configuration URL
    if (
        hasattr(linter, "linter_rules_configuration_url")
        and linter.linter_rules_configuration_url is not None
    ):
        linter_doc_md += [
            f"- See [How to configure {linter.linter_name} rules]({linter.linter_rules_configuration_url})"
            "{target=_blank}"
        ]
    # Default rules
    if linter.config_file_name is not None and not is_plugin:
        config_file = f"TEMPLATES{os.path.sep}{linter.config_file_name}"
        other_config_names = get_other_config_file_names(linter)
        if other_config_names:
            linter_doc_md += [
                f"- MegaLinter uses `{linter.config_file_name}` when found in the workspace "
                f"or in its rules directories, otherwise the first of {other_config_names} found there"
            ]
        if os.path.isfile(f"{REPO_HOME}{os.path.sep}{config_file}"):
            missing_config = (
                "no custom config file is found"
                if linter.config_file_names
                else f"custom `{linter.config_file_name}` config file isn't found"
            )
            linter_doc_md += [
                f"  - If {missing_config}, "
                f"[{linter.config_file_name}]({TEMPLATES_URL_ROOT}/{linter.config_file_name}){{target=_blank}}"
                " will be used"
            ]
    # Inline disable rules
    if (
        hasattr(linter, "linter_rules_inline_disable_url")
        and linter.linter_rules_inline_disable_url is not None
    ):
        linter_doc_md += [
            f"- See [How to disable {linter.linter_name} rules in files]({linter.linter_rules_inline_disable_url})"
            "{target=_blank}"
        ]
    # Ignore configuration
    if (
        hasattr(linter, "linter_rules_ignore_config_url")
        and linter.linter_rules_ignore_config_url is not None
    ):
        linter_doc_md += [
            f"- See [How to ignore files and directories with {linter.linter_name}]"
            f"({linter.linter_rules_ignore_config_url})"
            "{target=_blank}"
        ]
        if linter.ignore_file_name is not None:
            ignore_file = f"TEMPLATES{os.path.sep}{linter.ignore_file_name}"
            if not is_plugin and os.path.isfile(
                f"{REPO_HOME}{os.path.sep}{ignore_file}"
            ):
                linter_doc_md += [
                    f"  - If custom `{linter.ignore_file_name}` ignore file is not found, "
                    f"[{linter.ignore_file_name}]({TEMPLATES_URL_ROOT}/{linter.ignore_file_name}){{target=_blank}}"
                    " will be used"
                ]
            else:
                linter_doc_md += [
                    f"  - You can define a `{linter.ignore_file_name}` file to ignore files and folders"
                ]
    # Rules configuration URL
    if hasattr(linter, "linter_rules_url") and linter.linter_rules_url is not None:
        linter_doc_md += [
            f"- See [Index of problems detected by {linter.linter_name}]({linter.linter_rules_url})"
            "{target=_blank}"
        ]
    linter_doc_md += [""]
    # Github repo svg preview
    repo = get_repo(linter)
    if repo is not None and repo.github is True:
        # pylint: disable=no-member
        linter_doc_md += [
            f"[![{repo.repo} - GitHub]("
            "https://github-stats-extended.vercel.app/api/pin/"
            f"?username={repo.owner}&repo={repo.repo}&show_owner=true)]"
            f"(https://github.com/{repo.owner}/{repo.repo}){{target=_blank}}",
            "",
            # pylint: enable=no-member
        ]
    else:
        logging.warning(f"Unable to find github repository for {linter.linter_name}")
    # Mega-linter variables
    activation_url = MKDOCS_URL_ROOT + "/config-activation/"
    apply_fixes_url = MKDOCS_URL_ROOT + "/config-apply-fixes/"
    if is_plugin:
        enable_line = (
            f"- With default activation, leave [ENABLE_LINTERS]({activation_url}) unset. "
            "Listing only this linter turns off other default checks. "
            "If you already restrict checks with `ENABLE` or `ENABLE_LINTERS`, "
            f"keep existing and inherited entries and add `{linter.name}` to `ENABLE_LINTERS` if needed."
        )
    else:
        enable_line = (
            f"- Enable {linter.linter_name} by adding `{linter.name}` "
            f"in [ENABLE_LINTERS variable]({activation_url})"
        )
    linter_doc_md += [
        "## Configuration in MegaLinter",
        "",
        enable_line,
        f"- Disable {linter.linter_name} by adding `{linter.name}` in [DISABLE_LINTERS variable]({activation_url})",
    ]
    if linter.cli_lint_fix_arg_name is not None:
        linter_doc_md += [
            "",
            f"- Enable **autofixes** by adding `{linter.name}` in [APPLY_FIXES variable]({apply_fixes_url})",
        ]
    linter_doc_md += [
        "",
        "| Variable | Description | Default value |",
        "| ----------------- | -------------- | -------------- |",
    ]
    if hasattr(linter, "activation_rules"):
        for rule in linter.activation_rules:
            rule_doc = (
                f"| {rule['variable']} | For {linter.linter_name} to be "
                f"active, {rule['variable']} must be "
            )
            if rule.get("type") == "variable_is_set":
                rule_doc += "defined and not empty | _(not set)_ |"
            else:
                rule_doc += (
                    f"`{rule['expected_value']}` | " f"`{rule['default_value']}` |"
                )
            linter_doc_md += [rule_doc]
    if hasattr(linter, "variables"):
        for variable in linter.variables:
            linter_doc_md += [
                f"| {variable['name']} | {variable['description']} | `{variable['default_value']}` |"
            ]
    # Betterleaks has linter-specific PR scan variables that are consumed
    # by BetterleaksLinter and documented from the descriptor, but they are
    # not otherwise added to the generated MegaLinter configuration schema.
    # Keep this narrow until descriptor variables carry enough type metadata
    # to generate schema entries generically.
    if linter.name == "REPOSITORY_BETTERLEAKS":
        add_schema(
            [
                [
                    "REPOSITORY_BETTERLEAKS_PR_COMMITS_SCAN",
                    {
                        "description": (
                            "REPOSITORY_BETTERLEAKS: Scan only commits in "
                            "the current Pull Request/Merge Request"
                        ),
                        "type": "boolean",
                        "title": (
                            f"{title_prefix}REPOSITORY_BETTERLEAKS: "
                            "Scan Pull Request/Merge Request commits"
                        ),
                        "default": False,
                    },
                ],
                [
                    "REPOSITORY_BETTERLEAKS_PR_SOURCE_SHA",
                    {
                        "description": (
                            "REPOSITORY_BETTERLEAKS: Source commit SHA of "
                            "the Pull Request/Merge Request"
                        ),
                        "type": "string",
                        "title": (
                            f"{title_prefix}REPOSITORY_BETTERLEAKS: "
                            "Pull Request/Merge Request source SHA"
                        ),
                        "default": "",
                    },
                ],
                [
                    "REPOSITORY_BETTERLEAKS_PR_TARGET_SHA",
                    {
                        "description": (
                            "REPOSITORY_BETTERLEAKS: Target commit SHA of "
                            "the Pull Request/Merge Request"
                        ),
                        "type": "string",
                        "title": (
                            f"{title_prefix}REPOSITORY_BETTERLEAKS: "
                            "Pull Request/Merge Request target SHA"
                        ),
                        "default": "",
                    },
                ],
            ]
        )
    # Trivy linters expose vulnerability database mirrors and download
    # retry settings consumed by TrivyLinter. Same narrow approach as
    # betterleaks above: their descriptor variables are converted into
    # configuration schema entries from their known name suffixes.
    if linter.name in TRIVY_DB_SCHEMA_LINTERS:
        add_schema(build_trivy_db_config_schema_variables(linter, title_prefix))
    linter_doc_md += [
        f"| {linter.name}_ARGUMENTS | User custom arguments to add in linter CLI call<br/>"
        f'Ex: `-s --foo "bar"` |  |'
    ]
    linter_doc_md += [
        f"| {linter.name}_COMMAND_REMOVE_ARGUMENTS | User custom arguments to remove "
        "from command line before calling the linter<br/>"
        f'Ex: `-s --foo "bar"` |  |'
    ]
    # Files can be filtered only in cli_lint_mode is file or list_of_files
    linter_doc_md += [
        f"| {linter.name}_FILTER_REGEX_INCLUDE | "
        "Custom regex including filter<br/>Ex: `(src\\|lib)`"
        + (
            f"<br/>⚠️ Not available with {linter.name}_CLI_LINT_MODE = project "
            if "project" in linter.supported_cli_lint_modes
            else " "
        )
        + "| Exclude no file |"
    ]

    linter_doc_md += [
        f"| {linter.name}_FILTER_REGEX_EXCLUDE | "
        "Custom regex excluding filter<br/>Ex: `(test\\|examples)`"
        + (
            f"<br/>⚠️ Not available with {linter.name}_CLI_LINT_MODE = project "
            if "project" in linter.supported_cli_lint_modes
            else " "
        )
        + "| Exclude no file |"
    ]
    add_schema(
        [
            [
                f"{linter.name}_FILTER_REGEX_INCLUDE",
                {
                    "description": (
                        f"{linter.name}: "
                        "Custom regex including filter: "
                        "only files matching this regex will be linted."
                        f" ⚠️ Not available with {linter.name}_CLI_LINT_MODE = project"
                        if "project" in linter.supported_cli_lint_modes
                        else ""
                    ),
                    "type": ["string", "array"],
                    "items": {"type": "string"},
                    "title": f"{title_prefix}{linter.name}: Including Regex",
                    "x-doc-key": "config-filtering",
                },
            ],
            [
                f"{linter.name}_FILTER_REGEX_EXCLUDE",
                {
                    "description": (
                        f"{linter.name}: "
                        "Custom regex excluding filter: "
                        "files matching this regex will NOT be linted."
                        f" ⚠️ Not available with {linter.name}_CLI_LINT_MODE = project"
                        if "project" in linter.supported_cli_lint_modes
                        else ""
                    ),
                    "type": ["string", "array"],
                    "items": {"type": "string"},
                    "title": f"{title_prefix}{linter.name}: Excluding Regex",
                    "x-doc-key": "config-filtering",
                },
            ],
        ]
    )
    # cli_lint_mode can be overridden by user config
    cli_lint_mode_doc_md = (
        f"| {linter.name}_CLI_LINT_MODE | Override default CLI lint mode<br/>"
    )
    cli_lint_modes_doc_md = []
    if "file" in linter.supported_cli_lint_modes:
        cli_lint_modes_doc_md.append("- `file`: Calls the linter for each file")
    if "list_of_files" in linter.supported_cli_lint_modes:
        cli_lint_modes_doc_md.append(
            "- `list_of_files`: Call the linter with the list of files as argument"
        )
    if "project" in linter.supported_cli_lint_modes:
        cli_lint_modes_doc_md.append(
            "- `project`: Call the linter from the root of the project"
        )
    cli_lint_mode_doc_md += "<br/>".join(cli_lint_modes_doc_md)
    cli_lint_mode_doc_md += f" | `{linter.cli_lint_mode}` |"
    linter_doc_md += [cli_lint_mode_doc_md]
    enum = linter.supported_cli_lint_modes
    add_schema(
        [
            [
                f"{linter.name}_CLI_LINT_MODE",
                {
                    "description": (
                        f"{linter.name}: "
                        "Override default CLI lint mode used to call the linter (rarely needed)"
                    ),
                    "type": "string",
                    "title": f"{title_prefix}{linter.name}: CLI lint mode",
                    "default": linter.cli_lint_mode,
                    "enum": enum,
                    "x-doc-key": "config-cli-lint-mode",
                },
            ]
        ]
    )

    # Excluded directories forwarding can be disabled for project lint mode
    if "project" in linter.supported_cli_lint_modes:
        linter_doc_md += [
            f"| {linter.name}_FORWARD_EXCLUDED_DIRECTORIES | In project CLI lint mode, forward "
            "excluded directories (EXCLUDED_DIRECTORIES + ADDITIONAL_EXCLUDED_DIRECTORIES, and "
            ".gitignored directories when IGNORE_GITIGNORED_FILES is true) to the "
            "linter through its native exclusion arguments or generated ignore/config files | `true` |"
        ]
        add_schema(
            [
                [
                    f"{linter.name}_FORWARD_EXCLUDED_DIRECTORIES",
                    {
                        "description": (
                            f"{linter.name}: "
                            "In project CLI lint mode, forward excluded directories to the "
                            "linter through its native exclusion arguments or generated "
                            "ignore/config files"
                        ),
                        "type": "boolean",
                        "title": (
                            f"{title_prefix}{linter.name}: "
                            "Forward excluded directories in project lint mode"
                        ),
                        "default": True,
                    },
                ]
            ]
        )

    # File extensions & file names override if not "lint_all_files"
    if linter.lint_all_files is False:
        file_extensions_default = dump_as_json(
            linter.file_extensions, "Exclude every file"
        )
        file_names_regex_default = dump_as_json(
            linter.file_names_regex, "Include every file"
        )
        linter_doc_md += [
            # FILE_EXTENSIONS
            f"| {linter.name}_FILE_EXTENSIONS | Allowed file extensions."
            f' `"*"` matches any extension, `""` matches empty extension. Empty list excludes all files<br/>'
            f'Ex: `[".py", ""]` | {file_extensions_default} |',
            # FILE_NAMES_REGEX
            f"| {linter.name}_FILE_NAMES_REGEX | File name regex filters. Regular expression list for"
            f" filtering files by their base names using regex full match. Empty list includes all files<br/>"
            f'Ex: `["Dockerfile(-.+)?", "Jenkinsfile"]` '
            f"| {file_names_regex_default} |",
        ]
        add_schema(
            [
                [
                    f"{linter.name}_FILE_EXTENSIONS",
                    {
                        "description": (
                            f"{linter.name}: "
                            "Override descriptor/linter matching files extensions that will be used "
                            "to select files to lint"
                        ),
                        "type": "array",
                        "title": (
                            title_prefix + f"{linter.name}: Matching files extensions"
                        ),
                        "default": linter.file_extensions,
                        "examples": [".py", ".myext"],
                        "items": {"type": "string"},
                    },
                ],
                [
                    f"{linter.name}_FILE_NAMES_REGEX",
                    {
                        "description": (
                            f"{linter.name}: "
                            "Override descriptor/linter matching file name regexes that will be used "
                            "to select files to lint"
                        ),
                        "type": "array",
                        "title": (
                            title_prefix + f"{linter.name}: Matching file name regexes"
                        ),
                        "default": linter.file_names_regex,
                        "examples": ["Dockerfile(-.+)?", "Jenkinsfile"],
                        "items": {"type": "string"},
                    },
                ],
            ]
        )
    else:
        remove_schema(
            [f"{linter.name}_FILE_EXTENSIONS", f"{linter.name}_FILE_NAMES_REGEX"]
        )
    # Pre/post commands & unsecured variables
    linter_doc_md += [
        f"| {linter.name}_PRE_COMMANDS | List of bash commands to run before the linter"
        f"| {dump_as_json(linter.pre_commands, 'None')} |",
        f"| {linter.name}_POST_COMMANDS | List of bash commands to run after the linter"
        f"| {dump_as_json(linter.post_commands, 'None')} |",
        f"| {linter.name}_UNSECURED_ENV_VARIABLES  | List of env variables explicitly "
        + f"not filtered before calling {linter.name} and its pre/post commands"
        f"| {dump_as_json(linter.post_commands, 'None')} |",
    ]
    add_schema(
        [
            [
                f"{linter.name}_COMMAND_REMOVE_ARGUMENTS",
                {
                    "type": ["array", "string"],
                    "title": f"{title_prefix}{linter.name}: Custom remove arguments",
                    "description": f"{linter.name}: User custom arguments to remove before calling linter",
                    "examples:": ["--foo", "bar"],
                    "items": {"type": "string"},
                },
            ],
            [
                f"{linter.name}_ARGUMENTS",
                {
                    "type": ["array", "string"],
                    "title": f"{title_prefix}{linter.name}: Custom arguments",
                    "description": f"{linter.name}: User custom arguments to add in linter CLI call",
                    "examples:": ["--foo", "bar"],
                    "items": {"type": "string"},
                },
            ],
            [
                f"{linter.name}_PRE_COMMANDS",
                {
                    "title": f"{linter.name}: Pre-run commands",
                    "type": "array",
                    "description": (
                        title_prefix
                        + f"{linter.name}: Define bash commands to run before running {linter.name}"
                    ),
                    "examples": [
                        [
                            {
                                "command": "tflint --init",
                                "continue_if_failed": False,
                                "cwd": "workspace",
                            }
                        ]
                    ],
                    "items": {"$ref": "#/definitions/command_info"},
                },
            ],
            [
                f"{linter.name}_POST_COMMANDS",
                {
                    "title": f"{linter.name}: Post-run commands",
                    "type": "array",
                    "description": (
                        title_prefix
                        + f"{linter.name}: Define bash commands to run after running {linter.name}"
                    ),
                    "examples": [
                        [
                            {
                                "command": "npm run test",
                                "continue_if_failed": False,
                                "cwd": "workspace",
                            }
                        ]
                    ],
                    "items": {"$ref": "#/definitions/command_info"},
                },
            ],
            [
                f"{linter.name}_DISABLE_ERRORS",
                {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        f"{linter.name}: "
                        f"If true, {linter.name} doesn't make MegaLinter fail even if errors are found"
                    ),
                    "title": (title_prefix + f"{linter.name}: Disable errors"),
                },
            ],
            [
                f"{linter.name}_DISABLE_ERRORS_IF_LESS_THAN",
                {
                    "type": "number",
                    "default": 0,
                    "description": (
                        f"{linter.name}: "
                        f"If the number of errors found is less than this value, {linter.name} doesn't "
                        "make MegaLinter fail. Set it to the current number of errors plus "
                        "one to accept the errors you have today."
                    ),
                    "title": (
                        f"{title_prefix}{linter.name}: Errors stop blocking "
                        "when there are fewer than this number"
                    ),
                },
            ],
            [
                f"{linter.name}_TIMEOUT_SECONDS",
                {
                    "type": "integer",
                    "description": (
                        f"{linter.name}: "
                        f"Maximum duration in seconds of the {linter.name} run. When elapsed, "
                        "the linter process and its child processes are killed and reported "
                        "as an error (exit code 124). Overrides LINTER_TIMEOUT_SECONDS "
                        f"(default: {linter.cli_lint_timeout_seconds}). Set 0 to disable the timeout"
                    ),
                    "title": f"{title_prefix}{linter.name}: Timeout in seconds",
                    "examples": [3600, 0],
                },
            ],
            [
                f"{linter.name}_CLI_EXECUTABLE",
                {
                    "type": "array",
                    "default": [linter.cli_executable],
                    "description": (
                        f"{linter.name}: "
                        "Override CLI executable used to build the linter command line (rarely needed)"
                    ),
                    "title": f"{title_prefix}{linter.name}: CLI Executable",
                    "items": {"type": "string"},
                },
            ],
            [
                f"{linter.name}_UNSECURED_ENV_VARIABLES",
                {
                    "type": "array",
                    "default": [],
                    "description": "List of env variables explicitly "
                    + f"not filtered before calling {linter.name} and its pre/post commands",
                    "title": f"{title_prefix}{linter.name}: Unsecured env variables",
                    "items": {"type": "string"},
                    "x-doc-key": "config-variables-security/#unhide-variables-for-linters",
                },
            ],
        ]
    )

    if linter.config_file_name is not None:
        other_config_names = get_other_config_file_names(linter)
        config_file_default = f"`{linter.config_file_name}`" + (
            f", then {other_config_names}" if other_config_names else ""
        )
        linter_doc_md += [
            f"| {linter.name}_CONFIG_FILE | {linter.linter_name} configuration file name</br>"
            f"Use `LINTER_DEFAULT` to let the linter find it | "
            f"{config_file_default} |",
            f"| {linter.name}_RULES_PATH | Path where to find linter configuration file | "
            + (
                # MegaLinter has no default configuration file for the linters of plugins
                "Workspace folder |"
                if is_plugin
                else "Workspace folder, then MegaLinter default rules |"
            ),
        ]
        add_schema(
            [
                [
                    f"{linter.name}_CONFIG_FILE",
                    {
                        "type": "string",
                        "title": f"{title_prefix}{linter.name}: Custom config file name",
                        "default": linter.config_file_name,
                        "description": f"{linter.name}: User custom config file name if different from default"
                        + (
                            f" (without it, {other_config_names} are also searched after "
                            f"`{linter.config_file_name}`)"
                            if other_config_names
                            else ""
                        ),
                    },
                ],
                [
                    f"{linter.name}_RULES_PATH",
                    {
                        "type": "string",
                        "title": f"{title_prefix}{linter.name}: Custom config file path",
                        "description": f"{linter.name}: Path where to find linter configuration file",
                    },
                ],
            ]
        )
    remove_schema([f"{linter.name}_FILE_NAME"])
    default_disable_errors = "true" if linter.is_formatter is True else "false"
    linter_doc_md += [
        f"| {linter.name}_DISABLE_ERRORS | Run linter but consider errors as warnings |"
        f" `{default_disable_errors}` |",
        f"| {linter.name}_DISABLE_ERRORS_IF_LESS_THAN | Errors stop blocking when there "
        f"are fewer than this number |"
        f" `0` |",
        f"| {linter.name}_TIMEOUT_SECONDS | Maximum duration in seconds of the linter run, "
        "after which the linter process and its child processes are killed and reported "
        "as an error (exit code 124). Overrides LINTER_TIMEOUT_SECONDS. 0 disables the timeout |"
        f" `{linter.cli_lint_timeout_seconds}` |",
        f"| {linter.name}_CLI_EXECUTABLE | Override CLI executable |"
        f" `{str(linter.cli_executable)}` |",
    ]

    if linter.files_sub_directory is not None:
        linter_doc_md += [
            f"| {linter.descriptor_id}_DIRECTORY | Directory containing {linter.descriptor_id} files"
            " (use `any` to always activate the linter)"
            f"| `{linter.files_sub_directory}` |"
        ]
        add_schema(
            [
                [
                    f"{linter.name}_DIRECTORY",
                    {
                        "type": "string",
                        "description": (
                            'Directory that must be found to activate linter. Use value "any" to always activate'
                        ),
                        "title": f"{title_prefix}{linter.name}: Directory containing {linter.descriptor_id} files",
                        "default": linter.files_sub_directory,
                    },
                ],
            ]
        )
    # IDE Integration
    if hasattr(linter, "ide"):
        linter_doc_md += ["", "## IDE Integration", ""]
        linter_doc_md += [
            f"Use {linter.linter_name} in your favorite IDE to catch errors before MegaLinter !",
            "",
        ]
        linter_doc_md += [
            "| <!-- --> | IDE | Extension Name | Install |",
            "| :--: | ----------------- | -------------- | :------: |",
        ]
        for ide, ide_extensions in linter.ide.items():
            for ide_extension in ide_extensions:
                ide_icon = ide
                if not os.path.isfile(f"{REPO_ICONS}/{ide}.ico"):
                    ide_icon = "default"
                icon_html = icon(
                    f"{DOCS_URL_RAW_ROOT}/assets/icons/{ide_icon}.ico",
                    "",
                    "",
                    ide_extension["name"],
                    32,
                )
                install_link = md_ide_install_link(ide, ide_extension)
                linter_doc_md += [
                    f"| {icon_html} | {md_ide(ide)} | [{ide_extension['name']}]({ide_extension['url']}) | "
                    f"{install_link} |"
                ]
    # Mega-linter flavors (a plugin is installed by MegaLinter when it loads it, in any flavor)
    if not is_plugin:
        linter_doc_md += [
            "",
            "## MegaLinter Flavors",
            "",
            "This linter is available in the following flavors",
            "",
        ]
        linter_doc_md += build_flavors_md_table(
            filter_linter_name=linter.name, replace_link=True
        )

    # Behind the scenes section
    linter_doc_md += ["", "## Behind the scenes", ""]
    # Criteria used by the linter to identify files to lint
    linter_doc_md += ["### How are identified applicable files", ""]
    if linter.files_sub_directory is not None:
        linter_doc_md += [
            f"- Activated only if sub-directory `{linter.files_sub_directory}` is found."
            f" (directory name can be overridden with `{linter.descriptor_id}_DIRECTORY`)"
        ]
    if len(linter.active_only_if_file_found) > 0:
        linter_doc_md += [
            f"- Activated only if one of these files is found:"
            f" `{', '.join(linter.active_only_if_file_found)}`"
        ]
    if linter.active_only_in_git_repository is True:
        linter_doc_md += ["- Activated only if the workspace is in a git repository"]
    if linter.lint_all_files is True:
        linter_doc_md += ["- If this linter is active, all files will always be linted"]
    if linter.lint_all_other_linters_files is True:
        linter_doc_md += [
            "- If this linter is active, all files linted by all other active linters will be linted"
        ]
    if len(linter.file_extensions) > 0:
        linter_doc_md += [f"- File extensions: `{'`, `'.join(linter.file_extensions)}`"]
    if len(linter.file_names_regex) > 0:
        linter_doc_md += [
            f"- File names (regex): `{'`, `'.join(linter.file_names_regex)}`"
        ]
    if len(linter.file_contains_regex) > 0:
        linter_doc_md += [
            f"- Detected file content (regex): `{'`, `'.join(linter.file_contains_regex)}`"
        ]
    if len(linter.file_names_not_ends_with) > 0:
        linter_doc_md += [
            f"- File name don't ends with: `{'`, `'.join(linter.file_names_not_ends_with)}`"
        ]
    linter_doc_md += [
        "",
        "<!-- markdownlint-disable -->",
        "<!-- /* cSpell:disable */ -->",
    ]  # Don't check spelling of examples and logs

    # Lint mode
    linter_doc_md += ["### How the linting is performed", ""]
    if "project" in linter.supported_cli_lint_modes:
        linter_doc_md += [
            f"{linter.linter_name} is called once on the whole project directory (`project` CLI lint mode)",
            "",
            "- filtering can not be done using MegaLinter configuration variables,"
            f"it must be done using {linter.linter_name} configuration or ignore file (if existing)",
            f"- `VALIDATE_ALL_CODEBASE: false` doesn't make {linter.linter_name} analyze only updated files",
        ]
    elif "list_of_files" in linter.supported_cli_lint_modes:
        linter_doc_md += [
            f"- {linter.linter_name} is called once with the list "
            "of files as arguments (`list_of_files` CLI lint mode)"
        ]
    elif "file" in linter.supported_cli_lint_modes:
        linter_doc_md += [
            f"- {linter.linter_name} is called one time by identified file (`file` CLI lint mode)"
        ]

    linter_doc_md += ["", "### Example calls", ""]
    for example in linter.examples:
        linter_doc_md += ["```shell", example, "```", ""]
    # Add help info
    with open(HELPS_FILE, "r", encoding="utf-8") as json_file:
        linter_helps = json.load(json_file)
        if not is_plugin and linter.linter_name in linter_helps:
            linter_doc_md += ["", "### Help content", "", "```shell"]
            linter_doc_md += linter_helps[linter.linter_name]
            linter_doc_md += ["```"]
    # Installation doc
    if is_plugin:
        linter_doc_md += get_plugin_install_md(linter, plugin["audit"])
    else:
        linter_doc_md += ["", "### Installation on mega-linter Docker image", ""]
        item = vars(linter)
        merge_install_attr(item)
        linter_doc_md += get_install_md(item)
        linter_doc_md += ["", "### Installation without Docker (native mode)", ""]
        linter_doc_md += get_native_install_md(item, linter.name)
    # Example log files (MegaLinter tests do not run the linters of plugins)
    test_report_folder = (
        REPO_HOME
        + os.path.sep
        + ".automation"
        + os.path.sep
        + "test"
        + os.path.sep
        + linter.test_folder
        + os.path.sep
        + DEFAULT_REPORT_FOLDER_NAME
    )
    success_log_file_example = (
        test_report_folder + os.path.sep + f"SUCCESS-{linter.name}.txt"
    )
    if not is_plugin and os.path.isfile(success_log_file_example):
        with open(success_log_file_example, "r", encoding="utf-8") as file:
            success_log_file_content = file.read()
        linter_doc_md += ["", "### Example success log", "", "```shell"]
        linter_doc_md += success_log_file_content.splitlines()
        linter_doc_md += ["```"]
    error_log_file_example = (
        test_report_folder + os.path.sep + f"ERROR-{linter.name}.txt"
    )
    if not is_plugin and os.path.isfile(error_log_file_example):
        with open(error_log_file_example, "r", encoding="utf-8") as file:
            success_log_file_content = file.read()
        linter_doc_md += ["", "### Example error log", "", "```shell"]
        linter_doc_md += success_log_file_content.splitlines()
        linter_doc_md += ["```"]

    # Known non-lint errors (common_linter_errors)
    linter_doc_md += build_common_linter_errors_md(linter)
    return linter_doc_md


def validate_common_linter_errors(linter):
    entries = getattr(linter, "common_linter_errors", None) or []
    if not entries:
        return
    linter_key = (getattr(linter, "name", None) or "").upper()
    if not linter_key:
        return
    expected_prefix = f"{linter_key}_ERROR_"
    for entry in entries:
        identifier = entry.get("identifier", "")
        if not identifier.startswith(expected_prefix):
            raise ValueError(
                f"common_linter_errors identifier '{identifier}' for linter "
                f"'{linter_key}' must start with '{expected_prefix}'"
            )


def build_common_linter_errors_md(linter):
    entries = getattr(linter, "common_linter_errors", None) or []
    if not entries:
        return []
    validate_common_linter_errors(linter)
    md = [
        "",
        "## Known errors and resolutions",
        "",
        (
            "When this linter fails for a known non-lint reason "
            "(remote service unavailable, malformed config, missing credentials, etc.), "
            "MegaLinter detects the pattern below in the linter output and surfaces the matching guidance."
        ),
        "",
    ]
    for entry in entries:
        identifier = entry.get("identifier", "")
        regex = entry.get("regex", "")
        message = entry.get("message", "")
        md += [f"### {identifier}", ""]
        md += ["**Detection pattern (regex):**", "", "```text", regex, "```", ""]
        md += ["**Resolution guidance:**", "", "```text"]
        md += message.splitlines()
        md += ["```", ""]
    return md


AGENT_SKILLS_FIX_LINTERS_DIR = f"{REPO_HOME}/skills/megalinter-fix/linters"
# Oldest MegaLinter version supported by the agent skills: the fix guides of the linters removed
# since then are kept, as this version still runs them (.claude/rules/agent-skills.md)
AGENT_SKILLS_MIN_VERSION = (10, 2, 0)
AGENT_SKILLS_MARKER_START = "<!-- generated-descriptor-info-start -->"
AGENT_SKILLS_MARKER_END = "<!-- generated-descriptor-info-end -->"


# Box of a linter page: fix its errors with a coding agent, from its fix guide of the megalinter-fix
# skill, and run it in native mode when it is fast enough for the agent loop
def build_agent_fix_md(linter):
    name = linter.linter_name
    fix_guide_url = (
        f"{ML_REPO_URL}/blob/{BRANCH}/skills/megalinter-fix/linters/"
        f"{linter.name.lower()}.md"
    )
    if linter.cli_lint_fix_arg_name is not None or (
        getattr(linter, "is_formatter", False) is True
    ):
        how = (
            "it applies the safe fixes of the linter, "
            "fixes the others from the rules documentation"
        )
    else:
        how = "it fixes the errors from the rules documentation"
    md = [
        '<div class="ml-agent-fix" markdown>',
        "",
        f"**Fix {name} errors with your coding agent**",
        "",
        f'Ask your agent to _"fix the {name} errors"_. With the '
        f"[MegaLinter plugin]({MKDOCS_URL_ROOT}/agent-plugins/), it follows the "
        f"[{name} fix guide]({fix_guide_url}){{target=_blank}}: {how}, "
        "and it asks you before disabling a rule.",
    ]
    native = getattr(linter, "native_install", None) or {}
    if len(native.get("platforms", [])) > 0:
        native_url = f"{MKDOCS_URL_ROOT}/install-native/"
        speed = getattr(linter, "linter_speed", None)
        if linter.cli_lint_mode == "project" or (speed is not None and speed <= 2):
            reason = (
                "it scans the whole repository"
                if linter.cli_lint_mode == "project"
                else "it is one of the slower linters"
            )
            md += [
                "",
                f"{name} also runs [without Docker]({native_url}), but {reason}: "
                "it is usually left to CI, where every pull request is checked.",
            ]
        else:
            md += [
                "",
                f"{name} runs [without Docker]({native_url}): add `{linter.name}` to "
                "`NATIVE_LINTERS` so your agent checks its changes in seconds.",
            ]
    return md + ["", "</div>"]


# A project-mode linter finds the files by itself: the filter reaches it only as whole folders,
# when MegaLinter can forward them
def build_agent_skills_exclude_filter_md(linter):
    key = linter.name
    if linter.cli_lint_mode != "project":
        return f"  - `{key}_FILTER_REGEX_EXCLUDE`: regex of files to exclude from this linter"
    config_files = [
        f"`{file_name}`"
        for file_name in (linter.config_file_name, linter.ignore_file_name)
        if file_name is not None
    ]
    own_config = f" ({' or '.join(config_files)})" if len(config_files) > 0 else ""
    if linter.has_project_exclude_forwarding():
        return (
            f"  - `{key}_FILTER_REGEX_EXCLUDE`: **whole folders only**, written with a final `/`"
            f" (ex: `(web/dist/|web/vendor/)`). {linter.linter_name} runs in `project` mode, where a"
            f" regex matching files is ignored: exclude files with the options of"
            f" {linter.linter_name} itself{own_config}."
            " `ADDITIONAL_EXCLUDED_DIRECTORIES` excludes folder names from every linter"
        )
    return (
        f"  - `{key}_FILTER_REGEX_EXCLUDE` and `ADDITIONAL_EXCLUDED_DIRECTORIES` are **ignored**:"
        f" {linter.linter_name} runs in `project` mode. Files can only be excluded with its own"
        f" options, if it has any{own_config}"
    )


def build_agent_skills_descriptor_info_md(linter):
    lang_lower, linter_name_lower, _descriptor_label = get_linter_base_info(linter)
    doc_url = f"{MKDOCS_URL_ROOT}/descriptors/{lang_lower}_{linter_name_lower}/"
    key = linter.name
    md = [
        f"- Linter: **{linter.linter_name}** (MegaLinter key: `{key}`)",
        f"- Descriptor: **{linter.descriptor_id}** ({linter.descriptor_type})",
        f"- MegaLinter documentation: <{doc_url}>",
    ]
    if linter.linter_url is not None:
        md += [f"- Official documentation: <{linter.linter_url}>"]
    if linter.cli_lint_fix_arg_name is not None or (
        getattr(linter, "is_formatter", False) is True
    ):
        md += [
            f"- Auto-fix support: **yes** — add `{key}` (or `all`) to the `APPLY_FIXES` variable, "
            f"or run locally `npx mega-linter-runner --linter {key} --fix` "
            "(runner and image versions follow `MEGALINTER_VERSION` of `.mega-linter.yml`: "
            "use `npx mega-linter-runner@beta` only when that property is `beta`)"
        ]
    else:
        md += ["- Auto-fix support: no (errors must be fixed manually)"]
    if linter.config_file_name is not None:
        other_config_names = get_other_config_file_names(linter)
        md += [
            f"- Configuration file: `{linter.config_file_name}` "
            + (
                f"(else {other_config_names}, in that order; "
                if other_config_names
                else "("
            )
            + f"custom path can be defined with `{key}_CONFIG_FILE`)"
        ]
    if linter.ignore_file_name is not None:
        md += [f"- Ignore file: `{linter.ignore_file_name}`"]
    if getattr(linter, "linter_rules_url", None) is not None:
        md += [f"- Rules index: <{linter.linter_rules_url}>"]
    if getattr(linter, "linter_rules_configuration_url", None) is not None:
        md += [f"- Rules configuration: <{linter.linter_rules_configuration_url}>"]
    if getattr(linter, "linter_rules_inline_disable_url", None) is not None:
        md += [
            f"- How to disable rules inline: <{linter.linter_rules_inline_disable_url}>"
        ]
    if getattr(linter, "linter_rules_ignore_config_url", None) is not None:
        md += [
            f"- How to ignore files and directories: <{linter.linter_rules_ignore_config_url}>"
        ]
    if getattr(linter, "cli_lint_errors_regex", None) is not None:
        md += [f"- Error line format (regex): `{linter.cli_lint_errors_regex}`"]
    md += [
        "- MegaLinter tuning variables (in `.mega-linter.yml`):",
        f"  - `DISABLE_LINTERS`: add `{key}` to fully disable this linter",
        f"  - `{key}_DISABLE_ERRORS: true`: keep the linter active but non-blocking",
        f"  - `{key}_DISABLE_ERRORS_IF_LESS_THAN: <number>`: block only when the error"
        " count reaches the threshold — useful on a first install to accept the"
        " existing technical debt while preventing it from growing",
        build_agent_skills_exclude_filter_md(linter),
        f"  - `{key}_ARGUMENTS`: additional CLI arguments for the linter",
    ]
    common_errors = getattr(linter, "common_linter_errors", None) or []
    if len(common_errors) > 0:
        md += [
            "- Known non-lint failure patterns (configuration/environment issues, "
            "see resolutions in the MegaLinter documentation page):"
        ]
        for entry in common_errors:
            md += [f"  - `{entry.get('identifier', '')}`"]
    return md


def replace_between_markers(file_path, start, end, content):
    file_content = Path(file_path).read_text(encoding="utf-8")
    start_pos = file_content.find(start)
    end_pos = file_content.find(end)
    if start_pos == -1 or end_pos == -1 or end_pos < start_pos:
        logging.warning(f"Markers not found in {file_path}: file left unchanged")
        return
    new_content = (
        file_content[: start_pos + len(start)]
        + "\n"
        + content
        + "\n"
        + file_content[end_pos:]
    )
    Path(file_path).write_text(new_content, encoding="utf-8")


def list_agent_skills_removed_linters_guides():
    guides = {}
    for key, info in REMOVED_LINTERS.items():
        file_name = f"{key.lower()}.md"
        removed_in = tuple(int(part) for part in info["removed_in"].split("."))
        if removed_in > AGENT_SKILLS_MIN_VERSION and os.path.isfile(
            os.path.join(AGENT_SKILLS_FIX_LINTERS_DIR, file_name)
        ):
            guides[key] = file_name
    return guides


def generate_agent_skills_fix_files():
    logging.info("Generating agent skills per-linter fix guides…")
    os.makedirs(AGENT_SKILLS_FIX_LINTERS_DIR, exist_ok=True)
    _descriptors, linters_by_type = list_descriptors_for_build()
    all_linters = []
    for type1 in linters_by_type:
        all_linters += linters_by_type[type1]
    index_rows = []
    valid_files = {"README.md"}
    for linter in all_linters:
        if getattr(linter, "disabled", False) is True:
            continue
        file_name = f"{linter.name.lower()}.md"
        valid_files.add(file_name)
        file_path = os.path.join(AGENT_SKILLS_FIX_LINTERS_DIR, file_name)
        info_block = "\n".join(build_agent_skills_descriptor_info_md(linter))
        if os.path.isfile(file_path):
            replace_between_markers(
                file_path,
                AGENT_SKILLS_MARKER_START,
                AGENT_SKILLS_MARKER_END,
                info_block,
            )
        else:
            scaffold = "\n".join(
                [
                    f"# Fix {linter.name} errors",
                    "",
                    AGENT_SKILLS_MARKER_START,
                    info_block,
                    AGENT_SKILLS_MARKER_END,
                    "",
                    "<!-- needs-enrichment -->",
                    "",
                    "## Fix instructions",
                    "",
                    f"No researched fix instructions are available yet for {linter.linter_name}.",
                    "Use the documentation links of the section above to:",
                    "",
                    "- understand each reported rule before changing code",
                    "- apply the linter auto-fix option when available and safe",
                    "- disable a rule inline or in the linter configuration file"
                    " only when fixing is not relevant",
                    "",
                ]
            )
            Path(file_path).write_text(scaffold, encoding="utf-8")
            logging.info(f"Scaffolded new agent skills fix guide {file_name}")
        index_rows += [
            f"| {linter.name} | {linter.descriptor_id} | [{file_name}]({file_name}) |"
        ]
    for key, file_name in list_agent_skills_removed_linters_guides().items():
        valid_files.add(file_name)
        index_rows += [f"| {key} | {key.split('_')[0]} | [{file_name}]({file_name}) |"]
    index_md = "\n".join(
        [
            "<!-- This file is automatically @generated by .automation/build.py,"
            " please don't update it manually -->",
            "",
            "# MegaLinter fix guides index",
            "",
            "One guide per linter: load a guide only when the related linter reports errors.",
            "",
            "| Linter key | Descriptor | Fix guide |",
            "| :--------- | :--------- | :-------- |",
        ]
        + index_rows
        + [""]
    )
    Path(os.path.join(AGENT_SKILLS_FIX_LINTERS_DIR, "README.md")).write_text(
        index_md, encoding="utf-8"
    )
    for existing_file in os.listdir(AGENT_SKILLS_FIX_LINTERS_DIR):
        existing_path = os.path.join(AGENT_SKILLS_FIX_LINTERS_DIR, existing_file)
        if (
            os.path.isfile(existing_path)
            and existing_file.endswith(".md")
            and existing_file not in valid_files
        ):
            logging.warning(
                f"Removing agent skills fix guide {existing_file} "
                "as it does not match any existing linter"
            )
            os.remove(existing_path)


def build_flavors_md_table(filter_linter_name=None, replace_link=False):
    # Docker Hub (disabled): add the column "Info"
    md_table = [
        "| <!-- --> | Flavor | Description | Embedded linters |",
        "| :------: | :----- | :---------- | :--------------: |",
    ]
    icon_html = icon(
        f"{DOCS_URL_RAW_ROOT}/assets/images/mega-linter-square.png",
        "",
        "",
        "Default MegaLinter Flavor",
        32,
    )
    _descriptors, linters_by_type = list_descriptors_for_build()
    linters_number = (
        count_active_linters(linters_by_type["language"])
        + count_active_linters(linters_by_type["format"])
        + count_active_linters(linters_by_type["tooling_format"])
        + count_active_linters(linters_by_type["other"])
    )
    # Docker Hub (disabled): add {docker_image_badge} {docker_pulls_badge} in the column "Info"
    # docker_image_badge = f"![Docker Image Size (tag)]({BASE_SHIELD_IMAGE_LINK}/{ML_DOCKER_IMAGE}/{VERSION_V})"
    # docker_pulls_badge = f"![Docker Pulls]({BASE_SHIELD_COUNT_LINK}/{ML_DOCKER_IMAGE})"
    md_line_all = (
        f"| {icon_html} | [all]({MKDOCS_URL_ROOT}/supported-linters/) | "
        f"Default MegaLinter Flavor | {str(linters_number)} |"
    )
    md_table += [md_line_all]
    all_flavors = megalinter.flavor_factory.get_all_flavors()
    for flavor_id, flavor in all_flavors.items():
        icon_html = icon(
            f"{DOCS_URL_RAW_ROOT}/assets/icons/{flavor_id}.ico",
            "",
            "",
            flavor_id,
            32,
        )
        linters_number = len(flavor["linters"])
        if (
            filter_linter_name is not None
            and filter_linter_name not in flavor["linters"]
        ):
            continue
        flavor_doc_url = f"{DOCS_URL_FLAVORS_ROOT}/{flavor_id}.md"
        # Docker Hub (disabled): add {docker_image_badge} {docker_pulls_badge} in the column "Info"
        # docker_image_badge = (
        #     f"![Docker Image Size (tag)]({BASE_SHIELD_IMAGE_LINK}/"
        #     f"{ML_DOCKER_IMAGE}-{flavor_id}/{VERSION_V})"
        # )
        # docker_pulls_badge = (
        #     f"![Docker Pulls]({BASE_SHIELD_COUNT_LINK}/"
        #     f"{ML_DOCKER_IMAGE}-{flavor_id})"
        # )
        md_line = (
            f"| {icon_html} | [{flavor_id}]({doc_url(flavor_doc_url)}) |"
            f" {flavor['label']} | {str(linters_number)} |"
        )
        if replace_link is True:
            md_line = (
                md_line.replace(DOCS_URL_FLAVORS_ROOT, MKDOCS_URL_ROOT + "/flavors")
                .replace(".md#readme", "/")
                .replace(".md", "/")
            )
        md_table += [md_line]
    return md_table


PLUGIN_STATUS_LABELS = {
    "ok": "✅ Complete",
    "incomplete": "⚠️ Incomplete",
    "invalid": "❌ Invalid",
    "unreachable": "❔ Unreachable",
}
PLUGIN_SARIF_LABELS = {
    "native": "✅ Output by the tool",
    "text": "✅ Converted from the text output",
    "unified_diff": "✅ Converted from the diff output",
    "whole_output": "✅ One result per failed run",
}
PLUGIN_LOCK_LABELS = {
    "fresh": "✅ Lock shipped by the plugin author, matching its descriptor",
    "stale": "❌ The lock shipped by the plugin does not match its descriptor",
    "none": "⚠️ No lock shipped by the plugin author",
    "unknown": "❔ The lock could not be fetched",
}


def read_plugins_catalog():
    with open(PLUGINS_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)["plugins"]


# Like the other tables of README.md: a link to the docs file, made relative in /docs
def plugin_page_url(plugin):
    return f"{DOCS_URL_ROOT}/plugins/{plugin_audit.plugin_slug(plugin['name'])}.md"


# compact: short cell of the catalog table, which has many columns
def plugin_native_cell(result, compact=False):
    linters = list(result.get("linters", {}).values())
    if not linters and result.get("status") == "unreachable":
        return "❔" if compact else "❔ Not checked yet"
    statuses = [linter["native"]["status"] for linter in linters]
    if not linters or all(status == "missing" for status in statuses):
        return "❌" if compact else "❌ Not supported"
    if any(status in ["missing", "invalid"] for status in statuses):
        return "❌" if compact else "❌ Invalid"
    platforms = min(len(linter["native"]["platforms"]) for linter in linters)
    icon = "✅" if platforms == len(NATIVE_PLATFORMS) else "⚠️"
    count = f"{platforms}/{len(NATIVE_PLATFORMS)}"
    return f"{icon} {count}" if compact else f"{icon} {count} platforms"


def plugin_sarif_cell(result):
    linters = list(result.get("linters", {}).values())
    if not linters and result.get("status") == "unreachable":
        return "❔"
    if linters and all(linter["sarif"] is not None for linter in linters):
        return "✅"
    return "❌"


# (category label, plugins) of each category having plugins, sorted by name
def plugins_by_category(plugins):
    by_category = []
    for category, label in plugin_trust.PLUGIN_CATEGORIES.items():
        category_plugins = sorted(
            [plugin for plugin in plugins if plugin["category"] == category],
            key=lambda plugin: plugin["name"].lower(),
        )
        if category_plugins:
            by_category.append((label, category_plugins))
    return by_category


# Live badge: the audit does not store values changing every day
def plugin_badge(kind, label, repository, link=""):
    return (
        f"[![{label}](https://img.shields.io/{kind}/{repository}?cacheSeconds=3600)]"
        f"(https://github.com/{repository}{link})"
    )


def plugin_flags_cell(result):
    if "flags" not in result:
        return plugin_trust.TRUST_FLAGS["repository_unknown"]["label"]
    labels = [plugin_trust.TRUST_FLAGS[flag]["label"] for flag in result["flags"]]
    return ", ".join(labels) or "None found"


# One table per category, from .automation/plugins.yml and the results of the plugins audit.
# compact: tables of README.md
def build_plugins_md_tables(compact=False):
    audit = plugin_audit.load_audit_file(PLUGINS_AUDIT_FILE)
    lines = []
    for label, plugins in plugins_by_category(read_plugins_catalog()):
        lines += ["", f"### {label}", ""]
        if compact:
            lines += [
                "| Name | Description | Created | Stars | Points to check |",
                "| :--- | :---------- | :-----: | :---: | :-------------- |",
            ]
        else:
            lines += [
                "| Name | Description | Maintainer (community) | Created | Stars "
                "| Points to check | Descriptor |",
                "| :--- | :---------- | :--------------------: | :-----: | :---: "
                "| :-------------- | :--------: |",
            ]
        for plugin in plugins:
            result = audit.get(plugin["name"]) or {}
            info = result.get("repository_info") or {}
            page_url = plugin["docUrl"]
            if result:
                page_url = (
                    f"{MKDOCS_URL_ROOT}/plugins/"
                    f"{plugin_audit.plugin_slug(plugin['name'])}/"
                    if compact
                    else plugin_page_url(plugin)
                )
            repository = info.get("name") or plugin_audit.github_repository(
                plugin["pluginUrl"]
            )
            stars = (
                plugin_badge("github/stars", "GitHub stars", repository)
                if repository
                else ""
            )
            cells = [f"[**{plugin['name']}**]({page_url})", plugin["description"]]
            if not compact:
                cells.append(plugin["author"])
            cells += [
                info.get("created_at", "")[:7],
                stars,
                plugin_flags_cell(result),
            ]
            if not compact:
                cells.append(PLUGIN_STATUS_LABELS.get(result.get("status"), ""))
            lines.append(f"| {' | '.join(cells)} |")
    return lines + [""]


# Values read from a community plugin descriptor: rendered as plain text, never as markdown or HTML
def plugin_md_text(value):
    text = html_escape(re.sub(r"\s+", " ", str(value)).strip(), quote=False)
    return re.sub(r"([\\`\[\]|])", r"\\\1", text)


def plugin_md_url(value):
    # No quote: the URL also goes into HTML attributes (logo, banner, links)
    if isinstance(value, str) and re.match(r"^https?://[^\s()<>\[\]`\"']+$", value):
        return value
    return None


# Lines of a ```text block: without backticks, a line can not close the block
def plugin_code_lines(lines):
    return [re.sub(r"\s+", " ", str(line)).replace("`", "'") for line in lines]


def plugin_requirement_lines(missing, with_fix):
    lines = []
    for scope, item in missing:
        scope_text = f" (`{plugin_code_lines([scope])[0]}`)" if scope else ""
        line = f"- **{plugin_audit.requirement_label(item)}**{scope_text}"
        check = plugin_audit.REQUIRED_CHECKS.get(item)
        if with_fix and check is not None:
            line += f": {check['impact']}. {check['fix']}"
        lines.append(line)
    return lines


def plugin_linter_md(key, linter):
    native = linter["native"]
    sarif = PLUGIN_SARIF_LABELS.get(linter["sarif"], "❌ Not available")
    linter_name = plugin_md_text(linter["linter_name"])
    linter_url = plugin_md_url(linter.get("linter_url"))
    lines = [
        f"### {plugin_md_text(key)}",
        "",
        (
            f"- Tool: [{linter_name}]({linter_url})"
            if linter_url
            else f"- Tool: {linter_name}"
        ),
        f"- SARIF output: {sarif}",
        "",
        "| Platform | Native mode |",
        "| :------- | :---------- |",
    ]
    for platform in NATIVE_PLATFORMS:
        if platform in native["platforms"] and native["status"] != "invalid":
            cell = "✅ Supported"
        elif platform in native["platforms"]:
            cell = "❌ Declared, but `native_install` is invalid"
        elif platform in native["unsupported"]:
            cell = "❌ " + plugin_md_text(native["unsupported"][platform])
        else:
            cell = "❌ Not declared"
        lines.append(f"| {platform} | {cell} |")
    lines.append("")
    if native["errors"]:
        lines += ["Errors in `native_install`:", "", "```text"]
        lines += plugin_code_lines(native["errors"])
        lines += ["```", ""]
    return lines


PLUGIN_NATIVE_NOTE = (
    "> **Native mode** ignores `PLUGINS` by default. With "
    "[explicit repository trust](../install-native.md#security-model), "
    "MegaLinter loads the descriptor but never runs the plugin's install commands."
)
# Keys of a plugin descriptor rendered in code blocks or inline code, never as markdown
PLUGIN_CODE_KEYS = [
    "examples",
    "install",
    "native_install",
    "cli_lint_errors_regex",
    "file_names_regex",
    "file_contains_regex",
    "file_names_not_ends_with",
    "file_extensions",
    "active_only_if_file_found",
    "cli_executable",
    "cli_lint_extra_args",
    "sarif_text_regex",
    # common_linter_errors entries, rendered in ```text blocks
    "regex",
    "message",
]
PLUGIN_MULTILINE_KEYS = [
    "linter_text",
    "deprecated_description",
    "disabled_reason",
    "dockerfile",
]
PLUGIN_IDENTIFIER_REGEX = re.compile(r"^[A-Za-z0-9_]+$")
# Keys of a plugin descriptor (properties, IDE names, platforms, variables): some are rendered as is
PLUGIN_KEY_REGEX = re.compile(r"^[A-Za-z0-9_./-]+$")


# Values of a community plugin descriptor, before they reach the generator of linter pages:
# http(s) URLs only, no backticks (code blocks), HTML escaped and links to http(s) only outside code
def sanitize_plugin_value(value, key="", in_code=False):
    if isinstance(value, dict):
        sanitized = {}
        for child_key, child_value in value.items():
            if (
                not isinstance(child_key, str)
                or child_key == "class"
                or not PLUGIN_KEY_REGEX.match(child_key)
            ):
                continue
            child = sanitize_plugin_value(
                child_value, child_key, in_code or child_key in PLUGIN_CODE_KEYS
            )
            if child is not None:
                sanitized[child_key] = child
        return sanitized
    if isinstance(value, list):
        items = [sanitize_plugin_value(item, key, in_code) for item in value]
        return [item for item in items if item is not None]
    if not isinstance(value, str):
        return value
    if key == "url" or key.endswith("_url"):
        return plugin_md_url(value)
    text = value.replace("`", "'")
    if key not in PLUGIN_MULTILINE_KEYS:
        text = re.sub(r"\s+", " ", text).strip()
    if in_code:
        return text
    # Quotes escaped too: values like linter_name go into HTML attributes (alt of the logo)
    text = html_escape(text, quote=True)
    text = re.sub(r"\]\(\s*(?!https?://)[^)]*\)", "]", text)
    # Reference-style link definitions to anything else than http(s) are made plain text
    return re.sub(r"(?m)^([ \t]*)\[(?=[^\]\n]*\]:(?!\s*https?://))", r"\1\\[", text)


# Linters of a plugin, built from its descriptor stored by the plugins audit
def build_plugin_linters(plugin, result):
    descriptor = (result or {}).get("descriptor")
    if not isinstance(descriptor, dict) or not result.get("linters"):
        return []
    sanitized = sanitize_plugin_value(descriptor)
    # Identifiers are used in headings and variable names: keep only safe ones
    if not PLUGIN_IDENTIFIER_REGEX.match(str(sanitized.get("descriptor_id", ""))):
        return []
    for linter in sanitized.get("linters") or []:
        if isinstance(linter, dict) and not PLUGIN_IDENTIFIER_REGEX.match(
            str(linter.get("name", "NAME"))
        ):
            linter.pop("name")
    sanitized["is_plugin"] = True
    folder = tempfile.mkdtemp(prefix="megalinter-plugin-doc-")
    descriptor_file = os.path.join(
        folder, f"{plugin_audit.plugin_slug(plugin['name'])}.megalinter-descriptor.yml"
    )
    try:
        with open(descriptor_file, "w", encoding="utf-8") as f:
            yaml.safe_dump(sanitized, f)
        # A malformed community descriptor gives a page without the linter details
        try:
            linters = megalinter.linter_factory.build_descriptor_linters(
                descriptor_file, {"request_id": "build"}
            )
        except Exception as e:
            logging.warning(
                f"Plugin {plugin['name']}: unable to build its linters: {e}"
            )
            return []
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return [linter for linter in linters if linter.name in result["linters"]]


def plugin_danger_md(plugin):
    return [
        '!!! danger "Community plugin: use it at your own risk"',
        "",
        f"    {PLUGIN_TRUST_DISCLAIMER}",
        "",
        "    Being listed here is not an endorsement. Read "
        "[Risks of community plugins](../plugins.md#risks-of-community-plugins) first.",
        "",
        f"    This plugin is maintained by {plugin['author']}.",
        "",
    ]


# Facts about the repository of the plugin, and points to check before using it
def plugin_trust_md(result):
    lines = ["## Before using this plugin", ""]
    info = result.get("repository_info")
    if info is not None:
        repository = info["name"]
        owner = repository.split("/")[0]
        license_id = info["license"]
        if license_id == "NOASSERTION":
            license_id = "Not recognized by GitHub"
        lines += [
            "These facts are about the repository hosting the plugin descriptor, which may not "
            "be the one of the linter it runs.",
            "",
            "| Repository | " + f"[{repository}](https://github.com/{repository}) |",
            "| :--------- | :----- |",
            f"| Created | {info['created_at']} |",
            f"| Owner | [{owner}](https://github.com/{owner}) ({info['owner_type']}, on GitHub "
            f"since {info['owner_created_at']}) |",
            f"| License | {license_id or 'None found'} |",
            "| Activity | "
            + plugin_badge(
                "github/last-commit", "GitHub last commit", repository, "/commits"
            )
            + " |",
            "| Popularity | "
            + plugin_badge("github/stars", "GitHub stars", repository)
            + " "
            + plugin_badge("github/forks", "GitHub forks", repository, "/forks")
            + " "
            + plugin_badge(
                "github/contributors",
                "GitHub contributors",
                repository,
                "/graphs/contributors",
            )
            + " |",
        ]
        if info["scorecard"]:
            lines.append(
                "| Security practices | [![OpenSSF Scorecard]"
                f"(https://api.scorecard.dev/projects/github.com/{repository}/badge)]"
                f"(https://scorecard.dev/viewer/?uri=github.com/{repository}) |"
            )
        lines.append("")
    lines += ["### Points to check", ""]
    for flag in result.get("flags", ["repository_unknown"]):
        definition = plugin_trust.TRUST_FLAGS[flag]
        lines.append(f"- **{definition['label']}**: {definition['description']}")
        if flag == "unverified_install":
            # 2 spaces: mdx_truly_sane_lists does not nest a list indented by 4
            lines += [
                f"  - {plugin_trust.INSTALL_FINDINGS[finding]}"
                for finding in result["install_findings"]
            ]
    if result.get("flags") == []:
        lines.append("- No point found by the automatic checks")
    return lines + [
        "",
        "These points come from automatic checks. **A plugin without any of them is not proven "
        "to be safe**: read its descriptor and its install commands.",
        "",
    ]


def plugin_usage_md(plugin, result):
    raw_url = ((result or {}).get("raw_url") or plugin["pluginUrl"]).replace("`", "")
    pinned_url = (result or {}).get("pinned_url")
    lines = [
        "Append the descriptor URL to `PLUGINS` in `.mega-linter.yml`. Keep any existing plugins. "
        "In Docker, MegaLinter installs the plugin at startup. "
        "Standalone single-linter images skip plugins.",
        "",
        "```yaml",
        "PLUGINS:",
        f"  - {(pinned_url or raw_url).replace('`', '')}",
        "```",
    ]
    if pinned_url and pinned_url != raw_url:
        lines += [
            "",
            "This URL is **pinned to the commit** last checked by MegaLinter: the descriptor can "
            "not change without you knowing it. Review the changes before moving to another "
            "commit. What the install commands download is not pinned by this URL.",
            "",
            f"The descriptor followed by the catalog is [{raw_url}]({raw_url}): with this URL, "
            "you run every change of its author, without review.",
        ]
    return lines


def get_plugin_install_md(linter, linter_audit):
    dockerfile = []
    for install in [
        getattr(linter, "descriptor_install", None),
        getattr(linter, "install", None),
    ]:
        if isinstance(install, dict):
            dockerfile += install.get("dockerfile") or []
    lines = ["", "### Installation in Docker", ""]
    if dockerfile:
        lines += [
            "MegaLinter runs these commands when it loads the plugin (only `RUN` instructions):",
            "",
            "```dockerfile",
        ]
        lines += dockerfile
        lines += ["```"]
    else:
        lines += ["None"]
    lines += [
        "",
        "### Installation without Docker (native mode)",
        "",
        PLUGIN_NATIVE_NOTE,
        "",
    ]
    native_status = (linter_audit or {}).get("native", {}).get("status")
    if native_status not in ["ok", "partial"]:
        lines += [
            "Native installation details are unavailable for this linter. "
            "See [MegaLinter checks](#megalinter-checks)."
        ]
        return lines
    spec = spec_from_linter(linter)
    lines += ["The plugin declares the following installation details:", ""]
    return lines + get_native_install_md(vars(linter), linter.name, spec)


# Headings of the page of a linter, one level down to fit in the page of its plugin
def shift_md_headings(lines):
    shifted = []
    in_fence = False
    for line in "\n".join(lines).split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        elif not in_fence and re.match(r"^#{1,5} ", line):
            line = "#" + line
        shifted.append(line)
    return shifted


def insert_before_first_h2(lines, section):
    split = "\n".join(lines).split("\n")
    in_fence = False
    for index, line in enumerate(split):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            before = split[:index]
            if before and before[-1] != "":
                before += [""]
            return before + section + split[index:]
    return split + [""] + section


def plugin_checks_md(result):
    lines = [
        "## MegaLinter checks",
        "",
        f"These results last changed on {result['changed_at']}, and MegaLinter checks the "
        "plugins every day. The checks only look at the descriptor of the plugin: they do not "
        "review the plugin, nor the tool it runs.",
        "",
    ]
    if result["status"] == "unreachable":
        last_check = (
            "the results below come from the last successful check"
            if result.get("last_success_at")
            else "it has never been checked"
        )
        lines += [
            "> **The descriptor could not be fetched** "
            f"({plugin_md_text(result.get('fetch_error'))}): {last_check}.",
            "",
        ]
    lines += [
        "| Check | Result |",
        "| :---- | :----- |",
        f"| Descriptor | {PLUGIN_STATUS_LABELS[result['status']]} |",
        f"| Native mode | {plugin_native_cell(result)} |",
        f"| SARIF output | {plugin_sarif_cell(result)} |",
        f"| Native lock | {PLUGIN_LOCK_LABELS.get(result.get('lock'), '')} |",
        "",
        "### Required",
        "",
    ]
    required = plugin_audit.missing_requirements(result)
    lines += (
        ["Missing required items:", ""] + plugin_requirement_lines(required, True)
        if required
        else ["All required items are present."]
    )
    lines += ["", "### Recommended", ""]
    recommended = plugin_audit.missing_recommendations(result)
    lines += (
        ["Missing recommended items:", ""]
        + plugin_requirement_lines(recommended, False)
        if recommended
        else ["All recommended items are present."]
    )
    lines.append("")
    if result.get("errors"):
        lines += ["### Descriptor errors", "", "```text"]
        lines += plugin_code_lines(result["errors"])
        lines += ["```", ""]
    return lines


# (linter, page body) of each linter of a plugin, with the same sections as the pages of the
# MegaLinter linters, or [] when the descriptor of the plugin can not be documented this way
# (the page then lists the results of its checks only)
def build_plugin_linter_bodies(plugin, result):
    bodies = []
    for linter in build_plugin_linters(plugin, result):
        try:
            body = build_linter_doc_body(
                linter,
                plugin={"audit": result["linters"].get(linter.name)},
            )
        except Exception as e:
            logging.warning(
                f"Plugin {plugin['name']}: unable to document {linter.name}: {e}"
            )
            return []
        bodies.append((linter, body))
    return bodies


def plugin_missing_notice(result):
    missing = []
    for _scope, item in plugin_audit.missing_requirements(result):
        short = plugin_audit.REQUIRED_CHECKS[item]["short"]
        if short not in missing:
            missing.append(short)
    if not missing:
        return []
    return [
        f"> ⚠️ **Required items are missing in this plugin** ({', '.join(missing)}): "
        "see [MegaLinter checks](#megalinter-checks).",
        "",
    ]


def build_plugin_doc_md(plugin, result):
    name = plugin["name"]
    repository = result.get("repository") if result else None
    report_link = (
        f"[its repository](https://github.com/{repository}/issues)"
        if repository
        else f"[its documentation]({plugin['docUrl']})"
    )
    lines = [
        "---",
        f"title: {json.dumps(name + ' MegaLinter plugin')}",
        f"description: {json.dumps(md_to_text(plugin['description']).strip())}",
        "---",
        "<!-- markdownlint-disable MD013 MD033 MD041 MD046 -->",
        "<!-- Generated by .automation/build.py, please do not update manually -->",
    ]
    intro = plugin_danger_md(plugin) + [
        plugin["description"],
        "",
        f"- Documentation: [{plugin['docUrl']}]({plugin['docUrl']})",
        f"- Descriptor: [{plugin['pluginUrl']}]({plugin['pluginUrl']})",
        f"- Maintainer: {plugin['author']}",
        f"- Problems: report them on {report_link}, not to MegaLinter",
        "",
    ]
    if result is not None:
        intro += plugin_missing_notice(result)
    usage = (
        plugin_trust_md(result or {})
        + ["## Use this plugin", ""]
        + plugin_usage_md(plugin, result)
        + [""]
    )
    if result is None:
        lines += [f"# {name}", ""] + intro + usage
        lines += [
            "## MegaLinter checks",
            "",
            "This plugin has not been checked yet.",
            "",
        ]
        return "\n".join(lines)
    bodies = build_plugin_linter_bodies(plugin, result)
    if len(bodies) == 1:
        # The header of the linter (title, banner, badges) is the title of the page
        linter, body = bodies[0]
        header_size = 2 if getattr(linter, "linter_banner_image_url", None) else 1
        rest = body[header_size:]
        if rest and rest[0] == "":
            rest = rest[1:]
        # The usage section follows the text of the linter, before its first section
        lines += body[:header_size] + [""] + intro
        lines += insert_before_first_h2(rest, usage) + [""]
    else:
        lines += [f"# {name}", ""] + intro + usage
        for _linter, body in bodies:
            lines += shift_md_headings(body) + [""]
        if not bodies and result.get("linters"):
            lines += ["## Linters", ""]
            for key, linter in sorted(result["linters"].items()):
                lines += plugin_linter_md(key, linter)
    lines += plugin_checks_md(result)
    lines += [
        "### Plugin authors",
        "",
        "The requirements and how to fix them are described in "
        "[Create your own plugin](../plugins.md#create-your-own-plugin).",
        "",
    ]
    return "\n".join(lines)


# One documentation page per plugin, listed in the navigation under the plugins catalog
def generate_plugins_documentation():
    plugins = read_plugins_catalog()
    audit = plugin_audit.load_audit_file(PLUGINS_AUDIT_FILE)
    os.makedirs(DOCS_PLUGINS_DIR, exist_ok=True)
    page_names = set()
    nav_lines = []
    doc_pages = {}
    for plugin in plugins:
        slug = plugin_audit.plugin_slug(plugin["name"])
        page_names.add(f"{slug}.md")
        doc_pages[plugin_factory.plugin_page_key(plugin["pluginUrl"])] = slug
        with open(
            f"{DOCS_PLUGINS_DIR}/{slug}.md", "w", encoding="utf-8", newline="\n"
        ) as f:
            f.write(build_plugin_doc_md(plugin, audit.get(plugin["name"])))
    for label, category_plugins in plugins_by_category(plugins):
        nav_lines.append(f"      - {json.dumps(label)}:")
        nav_lines += [
            f'          - {json.dumps(plugin["name"])}: '
            f'"plugins/{plugin_audit.plugin_slug(plugin["name"])}.md"'
            for plugin in category_plugins
        ]
    for page in glob.glob(f"{DOCS_PLUGINS_DIR}/*.md"):
        if os.path.basename(page) not in page_names:
            os.remove(page)
    replace_in_file(
        f"{REPO_HOME}/mkdocs.yml",
        "# plugins-start",
        "# plugins-end",
        "\n".join(nav_lines),
    )
    # Lets the reporters link a plugin loaded by a run to its page
    with open(
        f"{REPO_HOME}/megalinter/descriptors/{plugin_factory.PLUGINS_PAGES_FILE_NAME}",
        "w",
        encoding="utf-8",
        newline="\n",
    ) as f:
        f.write(json.dumps(dict(sorted(doc_pages.items())), indent=2) + "\n")
    logging.info(f"Generated {len(page_names)} plugin pages in {DOCS_PLUGINS_DIR}")


def update_mkdocs_and_workflow_yml_with_flavors():
    mkdocs_yml = []
    gha_workflow_yml = ["        flavor:", "          ["]
    for flavor_id, _flavor_info in megalinter.flavor_factory.get_all_flavors().items():
        mkdocs_yml += [f'      - "{flavor_id}": "flavors/{flavor_id}.md"']
        gha_workflow_yml += [f'            "{flavor_id}",']
    gha_workflow_yml += ["          ]"]
    # Update mkdocs.yml file
    replace_in_file(
        f"{REPO_HOME}/mkdocs.yml",
        "# flavors-start",
        "# flavors-end",
        "\n".join(mkdocs_yml),
    )
    # Update Github actions workflow files
    replace_in_file(
        f"{REPO_HOME}/.github/workflows/deploy-BETA-flavors.yml",
        "# flavors-start",
        "# flavors-end",
        "\n".join(gha_workflow_yml),
    )
    replace_in_file(
        f"{REPO_HOME}/.github/workflows/deploy-RELEASE-flavors.yml",
        "# flavors-start",
        "# flavors-end",
        "\n".join(gha_workflow_yml),
    )


def requests_retry_session(
    retries=3,
    backoff_factor=0.5,
    status_forcelist=(500, 502, 504),
    session=None,
):
    session = session or requests.Session()
    retry = Retry(
        total=retries,
        read=retries,
        connect=retries,
        backoff_factor=backoff_factor,
        status_forcelist=status_forcelist,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def get_linter_base_info(linter):
    lang_lower = linter.descriptor_id.lower()
    linter_name_lower = linter.linter_name.lower().replace("-", "_")
    descriptor_label = (
        f"**{linter.descriptor_label}** ({linter.descriptor_id})"
        if hasattr(linter, "descriptor_label")
        else f"**{linter.descriptor_id}**"
    )
    return lang_lower, linter_name_lower, descriptor_label


# Other configuration file names searched after config_file_name, as markdown
def get_other_config_file_names(linter):
    other_names = [
        f"`{name}`"
        for name in (getattr(linter, "config_file_names", None) or [])
        if name != linter.config_file_name
    ]
    return ", ".join(other_names)


def get_install_md(item):
    linter_doc_md = []
    if "install" not in item:
        linter_doc_md += ["None"]
        return linter_doc_md
    if "dockerfile" in item["install"]:
        linter_doc_md += ["- Dockerfile commands :"]
        linter_doc_md += ["```dockerfile"]
        linter_doc_md += item["install"]["dockerfile"]
        linter_doc_md += ["```", ""]
    if "apk" in item["install"]:
        linter_doc_md += ["- APK packages (Linux):"]
        linter_doc_md += md_package_list(
            item["install"]["apk"],
            "apk",
            "  ",
            f"https://pkgs.alpinelinux.org/packages?branch=v{ALPINE_VERSION}&arch=x86_64&name=",
        )
    if "cargo" in item["install"]:
        linter_doc_md += ["- Cargo packages (Rust):"]
        linter_doc_md += md_package_list(
            item["install"]["cargo"],
            "cargo",
            "  ",
            "https://crates.io/crates/",
        )
    if "npm" in item["install"]:
        linter_doc_md += ["- NPM packages (node.js):"]
        linter_doc_md += md_package_list(
            item["install"]["npm"], "npm", "  ", "https://www.npmjs.com/package/"
        )
    if "pip" in item["install"]:
        linter_doc_md += ["- PIP packages (Python):"]
        linter_doc_md += md_package_list(
            item["install"]["pip"], "pip", "  ", "https://pypi.org/project/"
        )
    if "gem" in item["install"]:
        linter_doc_md += ["- GEM packages (Ruby) :"]
        linter_doc_md += md_package_list(
            item["install"]["gem"], "gem", "  ", "https://rubygems.org/gems/"
        )
    return linter_doc_md


NATIVE_PLATFORM_LABELS = {
    "linux/amd64": "Linux (x86-64)",
    "linux/arm64": "Linux (ARM64)",
    "darwin/amd64": "macOS (Intel)",
    "darwin/arm64": "macOS (Apple Silicon)",
    "windows/amd64": "Windows (Git Bash)",
}
NATIVE_FAMILY_LABELS = {
    "linux": "Linux",
    "darwin": "macOS",
    "windows": "Windows (Git Bash)",
}
NATIVE_METHOD_LABELS = {
    "pip": "Python package (isolated virtual environment)",
    "npm": "npm packages (isolated folder)",
    "gem": "Ruby gems",
    "go": "Go module",
    "dotnet_tool": ".NET tool",
    "powershell_module": "PowerShell module",
    "binary": "Verified release download",
    "runtime_provided": "Provided by the host",
}


@lru_cache(maxsize=1)
def native_specs_by_key():
    return {spec.key: spec for spec in load_native_specs()}


def native_tab_label(platforms, supported_platforms):
    labels = []
    for family, family_label in NATIVE_FAMILY_LABELS.items():
        family_supported = [p for p in supported_platforms if p.startswith(family)]
        family_group = [p for p in platforms if p.startswith(family)]
        if family_group and family_group == family_supported:
            labels.append(family_label)
        else:
            labels += [NATIVE_PLATFORM_LABELS[p] for p in family_group]
    return ", ".join(labels)


# spec: native spec of the linter of a plugin (default: the one of the MegaLinter descriptors)
def get_native_install_md(item, linter_key, spec=None):
    native = item.get("native_install")
    if not native:
        return ["Not available."]
    linter_doc_md = (
        [
            "This linter can run without Docker, see [native mode](https://megalinter.io/latest/install-native/).",
            "",
        ]
        if spec is None
        else []
    )
    linter_doc_md += [
        f"- Install method: {NATIVE_METHOD_LABELS.get(native['method'], native['method'])}",
    ]
    for requirement in native.get("requires", []):
        constraint = f" {requirement['version']}" if requirement.get("version") else ""
        linter_doc_md += [
            f"- Requires the {requirement['runtime']} runtime{constraint}"
        ]
    if spec is None:
        linter_doc_md += ["", "```yaml", f"NATIVE_LINTERS: [{linter_key}]", "```"]
    linter_doc_md += [
        "",
        "| Platform | Support |",
        "| :------- | :------ |",
    ]
    for platform, label in NATIVE_PLATFORM_LABELS.items():
        if platform in native.get("platforms", []):
            support = "✅"
        else:
            support = "❌ " + (native.get("unsupported") or {}).get(platform, "")
        linter_doc_md += [f"| {label} | {support} |"]
    groups = manual_install_groups(spec or native_specs_by_key()[linter_key])
    if not groups:
        return linter_doc_md + [""]
    supported_platforms = [p for group in groups for p in group.platforms]
    linter_doc_md += [""]
    for group in groups:
        linter_doc_md += [
            f'=== "{native_tab_label(group.platforms, supported_platforms)}"',
            "",
        ]
        linter_doc_md += [f"    {line}" if line else "" for line in group.lines]
        linter_doc_md += [""]
    return linter_doc_md


def doc_url(href):
    if (
        "/descriptors/" in href
        or "/flavors/" in href
        or "/licenses/" in href
        or "/reporters/" in href
    ) and "#" not in href:
        return href
    elif href.startswith("https://github") and "#" not in href:
        return href + "#readme"
    return href


def banner_link(src, alt, link, title, align, maxheight):
    return f"""
<div align=\"{align}\">
  <a href=\"{link}\" target=\"blank\" title=\"{title}\">
    <img src=\"{src}\" alt=\"{alt}\" height=\"{maxheight}px\" class=\"megalinter-banner\">
  </a>
</div>"""


def logo_link(src, alt, link, title, maxheight):
    return (
        f'<a href="{link}" target="blank" title="{title}">'
        f'<img src="{src}" alt="{alt}" height="{maxheight}px" class="megalinter-logo"></a>'
    )


def icon(src, alt, _link, _title, height):
    return (
        f'<img src="{src}" alt="{alt}" height="{height}px" class="megalinter-icon"></a>'
    )


def md_ide(ide):
    if ide in IDE_LIST:
        return f"[{IDE_LIST[ide]['label']}]({IDE_LIST[ide]['url']})"
    return ide


def md_ide_install_link(ide, ide_extension):
    item_name = None
    # Visual studio code plugins
    if ide == "vscode":
        if ide_extension["url"].startswith(
            "https://marketplace.visualstudio.com/items?itemName="
        ):
            item_name = dict(
                parse_urllib.parse_qsl(
                    parse_urllib.urlsplit(ide_extension["url"]).query
                )
            )["itemName"]
        elif ide_extension["url"].startswith(
            "https://marketplace.visualstudio.com/items/"
        ):
            item_name = ide_extension["url"].split("/items/", 1)[1]
        if item_name is not None:
            install_link = f"vscode:extension/{item_name}"
            return f"[![Install in VSCode]({md_get_install_button(ide)})]({install_link}){{target=_blank}}"
    # JetBrains Idea family editors plugins
    if ide == "idea":
        if ide_extension["url"].startswith("https://plugins.jetbrains.com/plugin/"):
            item_name = ide_extension["url"].split("/")[-1].split("-")[0]
        if item_name is not None and item_name.isnumeric():
            iframe_content = (
                f"https://plugins.jetbrains.com/embeddable/install/{item_name}"
            )
            return f'<iframe frameborder="none" width="245px" height="48px" src="{iframe_content}"></iframe>'
    return f"[Visit Web Site]({ide_extension['url']}){{target=_blank}}"


def md_get_install_button(key):
    image_file = f"{REPO_IMAGES}{os.path.sep}btn_install_{key}.png"
    if os.path.isfile(image_file):
        return f"{DOCS_URL_RAW_ROOT}/assets/images/btn_install_{key}.png"
    return f"{DOCS_URL_RAW_ROOT}/assets/images/btn_install_default.png"


def md_to_text(md):
    html = markdown.markdown(md)
    soup = BeautifulSoup(html, features="html.parser")
    return soup.get_text()


def get_repo(linter, check_github=True):
    if linter.linter_url:
        parse_res = parse(linter.linter_url)
        if parse_res is not None and (
            (check_github is True and parse_res.github is True) or check_github is False
        ):
            return parse_res
    if hasattr(linter, "linter_repo"):
        parse_res = parse(linter.linter_repo)
        if parse_res is not None and (
            (check_github is True and parse_res.github is True) or check_github is False
        ):
            return parse_res
    return None


def merge_install_attr(item):
    if "descriptor_install" not in item:
        return
    # Linters extending the same shared definition share its install dict: copy it, so the
    # packages of one descriptor are not added to the pages of the others
    item["install"] = dict(item.get("install") or {})
    for elt, elt_val in item["descriptor_install"].items():
        if elt in item["install"]:
            if elt == "dockerfile":
                item["install"][elt] = (
                    ["# Parent descriptor install"]
                    + elt_val
                    + ["# Linter install"]
                    + item["install"][elt]
                )
            else:
                item["install"][elt] = elt_val + item["install"][elt]


def md_package_list(package_list, type, indent, start_url):
    res = []
    for package in package_list:
        package_name = package
        end_url = package

        if type == "cargo":  # cargo specific version
            match = re.search(r"(.*)@(.*)", package)

            if match:
                package_id = match.group(1)
                package_version = get_arg_variable_value(match.group(2))

                if package_version is not None:
                    package_name = f"{package_id}@{package_version}"
                    end_url = f"{package_id}/{package_version}"
                else:
                    package_name = package_id
                    end_url = package_id
        elif type == "npm":  # npm specific version
            match = re.search(r"(.*)@(.*)", package)

            if match:
                package_id = match.group(1)
                package_version = get_arg_variable_value(match.group(2))

                if package_version is not None:
                    package_name = f"{package_id}@{package_version}"
                    end_url = f"{package_id}/v/{package_version}"
                else:
                    package_name = package_id
                    end_url = package_id
        elif type == "pip":  # py specific version
            match = re.search(r"(.*)==(.*)", package)

            if match:
                package_id = match.group(1)
                package_version = get_arg_variable_value(match.group(2))

                if package_version is not None:
                    package_name = f"{package_id}=={package_version}"
                    end_url = f"{package_id}/{package_version}"
                else:
                    package_name = package_id
                    end_url = package_id
        elif type == "gem":  # gem specific version
            match = re.search(r"(.*):(.*)", package)

            if match:
                package_id = match.group(1)
                package_version = get_arg_variable_value(match.group(2))

                if package_version is not None:
                    package_name = f"{package_id}:{package_version}"
                    end_url = f"{package_id}/versions/{package_version}"
                else:
                    package_name = package_id
                    end_url = package_id

        res += [f"{indent}- [{package_name}]({start_url}{end_url})"]
    return res


def get_arg_variable_value(package_version):
    extracted_version = re.search(r"\$\{(.*)\}", package_version).group(1)

    if extracted_version in MAIN_DOCKERFILE_ARGS_MAP:
        return MAIN_DOCKERFILE_ARGS_MAP[extracted_version]
    else:
        return None


def replace_in_file(file_path, start, end, content, add_new_line=True):
    # Read in the file
    file_content = Path(file_path).read_text(encoding="utf-8")
    # Detect markdown headers if in replacement
    header_content = None
    header_matches = re.findall(
        r"<!-- markdown-headers\n(.*)\n-->", content, re.MULTILINE | re.DOTALL
    )
    if header_matches and len(header_matches) > 0:
        # Get text between markdown-headers tag
        header_content = header_matches[0]
        content = re.sub(
            r"<!-- markdown-headers\n.*?\n-->",
            "",
            content,
            count=1,
            flags=re.MULTILINE | re.DOTALL,
        )[1:]
    # Replace the target string
    if add_new_line is True:
        replacement = f"{start}\n{content}\n{end}"
    else:
        replacement = f"{start}{content}{end}"
    regex = rf"{start}([\s\S]*?){end}"
    file_content = re.sub(regex, replacement, file_content, count=1, flags=re.DOTALL)
    # Add / replace header if necessary
    if header_content is not None:
        existing_header_matches = re.findall(
            r"---\n(.*)\n---", file_content, re.MULTILINE | re.DOTALL
        )
        if (
            existing_header_matches
            and len(existing_header_matches) > 0
            and file_content.startswith("---")
        ):
            file_content = re.sub(
                r"---\n.*?\n---",
                header_content,
                file_content,
                count=1,
                flags=re.MULTILINE | re.DOTALL,
            )
        else:
            file_content = header_content + "\n" + file_content
    # Write the file out again
    file = Path(file_path)
    file.write_text(file_content, encoding="utf-8")
    logging.info("Updated " + file.name + " between " + start + " and " + end)


_ENUM_LABEL_SMALL_WORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "but",
    "by",
    "for",
    "in",
    "nor",
    "of",
    "on",
    "or",
    "per",
    "the",
    "to",
    "via",
    "vs",
    "with",
}


def _enum_value_to_label(value: Any) -> str:
    if isinstance(value, str):
        normalized = re.sub(r"[_-]+", " ", value).strip()
        normalized = re.sub(r"\s+", " ", normalized)
        if not normalized:
            return "(empty)"

        # Preserve already-cased values (acronyms / CamelCase / mixed casing)
        if re.search(r"[A-Z]", normalized):
            return normalized

        words = normalized.split(" ")
        labeled_words: list[str] = []
        for i, word in enumerate(words):
            lower_word = word.lower()
            if i > 0 and lower_word in _ENUM_LABEL_SMALL_WORDS:
                labeled_words.append(lower_word)
            else:
                labeled_words.append(lower_word[:1].upper() + lower_word[1:])
        return " ".join(labeled_words)

    return str(value)


def _ensure_enum_names(schema_fragment: Any) -> bool:
    changed = False
    if isinstance(schema_fragment, dict):
        if (
            "enum" in schema_fragment
            and "enumNames" not in schema_fragment
            and isinstance(schema_fragment["enum"], list)
        ):
            schema_fragment["enumNames"] = [
                _enum_value_to_label(enum_value)
                for enum_value in schema_fragment["enum"]
            ]
            changed = True

        for child_value in schema_fragment.values():
            changed = _ensure_enum_names(child_value) or changed
    elif isinstance(schema_fragment, list):
        for item in schema_fragment:
            changed = _ensure_enum_names(item) or changed
    return changed


_CONFIG_SCHEMA_IDS_CACHE: dict[str, Any] = {
    "descriptor_ids_sorted": None,
    "linter_ids_sorted": None,
}


def _is_removed_linter_related_variable(property_name: str) -> bool:
    # Removed linters can still leave legacy variables in schema; ignore them for checks.
    return is_removed_related_variable(property_name)


def _collect_descriptor_ids_sorted() -> list[str]:
    cached = _CONFIG_SCHEMA_IDS_CACHE.get("descriptor_ids_sorted")
    if isinstance(cached, list):
        return cached

    descriptor_ids: set[str] = set()
    descriptor_files = megalinter.linter_factory.list_descriptor_files()
    for descriptor_file in descriptor_files:
        descriptor = megalinter.linter_factory.build_descriptor_info(descriptor_file)
        if isinstance(descriptor, dict):
            descriptor_id = descriptor.get("descriptor_id")
            if isinstance(descriptor_id, str) and descriptor_id:
                descriptor_ids.add(descriptor_id)

    sorted_ids = sorted(descriptor_ids, key=len, reverse=True)
    _CONFIG_SCHEMA_IDS_CACHE["descriptor_ids_sorted"] = sorted_ids
    return sorted_ids


def _collect_linter_ids_sorted() -> list[str]:
    cached = _CONFIG_SCHEMA_IDS_CACHE.get("linter_ids_sorted")
    if isinstance(cached, list):
        return cached

    linter_ids: set[str] = set()
    linters = megalinter.linter_factory.list_all_linters(({"request_id": "build"}))
    for linter in linters:
        linter_name = getattr(linter, "name", None)
        if isinstance(linter_name, str) and linter_name:
            linter_ids.add(linter_name)

    sorted_ids = sorted(linter_ids, key=len, reverse=True)
    _CONFIG_SCHEMA_IDS_CACHE["linter_ids_sorted"] = sorted_ids
    return sorted_ids


def _infer_config_schema_descriptor_or_linter_category(
    property_name: str,
) -> str | None:
    # Prefer linter ids over descriptor ids (linter ids usually start with descriptor id)
    for linter_id in _collect_linter_ids_sorted():
        if property_name == linter_id or property_name.startswith(linter_id + "_"):
            return linter_id

    for descriptor_id in _collect_descriptor_ids_sorted():
        if property_name == descriptor_id or property_name.startswith(
            descriptor_id + "_"
        ):
            return descriptor_id

    return None


def _infer_config_schema_section(property_name: str) -> str:
    if property_name.endswith("_UNSECURED_ENV_VARIABLES"):
        return "SECURITY"

    if property_name.endswith("_PRE_COMMANDS") or property_name.endswith(
        "_POST_COMMANDS"
    ):
        return "PREPOSTCOMMANDS"

    if property_name.endswith("_DISABLE_ERRORS") or property_name.endswith(
        "_DISABLE_ERRORS_IF_LESS_THAN"
    ):
        return "ERRORS"

    if property_name.endswith("_DIRECTORY"):
        return "ACTIVATION"

    if (
        "FILTER_REGEX" in property_name
        or property_name.endswith("_FILE_EXTENSIONS")
        or property_name.endswith("_FILE_NAMES_REGEX")
    ):
        return "SCOPE"

    if (
        property_name.endswith("_ARGUMENTS")
        or property_name.endswith("_COMMAND_REMOVE_ARGUMENTS")
        or property_name.endswith("_CLI_LINT_MODE")
        or property_name.endswith("_CLI_EXECUTABLE")
        or property_name.endswith("_CONFIG_FILE")
        or property_name.endswith("_RULES_PATH")
    ):
        return "LINTER_COMMAND"

    return "GENERAL"


def _infer_config_schema_x_order(property_name: str, section: str) -> int:
    # Order is meant to be used by schema doc tooling.
    # It is computed per-variable (not alphabetical), mainly within a category.
    section_rank = {
        "ACTIVATION": 100,
        "LINTER_COMMAND": 200,
        "SCOPE": 300,
        "ERRORS": 400,
        "PREPOSTCOMMANDS": 500,
        "SECURITY": 600,
        "GENERAL": 900,
    }.get(section, 900)

    # Within-section relevance ordering
    if section == "PREPOSTCOMMANDS":
        if property_name.endswith("_PRE_COMMANDS"):
            return section_rank * 1000 + 0
        if property_name.endswith("_POST_COMMANDS"):
            return section_rank * 1000 + 10

    if section == "ERRORS":
        if property_name.endswith("_DISABLE_ERRORS"):
            return section_rank * 1000 + 0
        if property_name.endswith("_DISABLE_ERRORS_IF_LESS_THAN"):
            return section_rank * 1000 + 10

    if section == "ACTIVATION":
        if property_name.endswith("_DIRECTORY"):
            return section_rank * 1000 + 0

    if section == "SCOPE":
        if property_name.endswith("_FILTER_REGEX_INCLUDE"):
            return section_rank * 1000 + 0
        if property_name.endswith("_FILTER_REGEX_EXCLUDE"):
            return section_rank * 1000 + 10
        if property_name.endswith("_FILE_EXTENSIONS"):
            return section_rank * 1000 + 20
        if property_name.endswith("_FILE_NAMES_REGEX"):
            return section_rank * 1000 + 30

    if section == "LINTER_COMMAND":
        if property_name.endswith("_CONFIG_FILE"):
            return section_rank * 1000 + 10
        if property_name.endswith("_ARGUMENTS"):
            return section_rank * 1000 + 20
        if property_name.endswith("_COMMAND_REMOVE_ARGUMENTS"):
            return section_rank * 1000 + 30
        if property_name.endswith("_RULES_PATH"):
            return section_rank * 1000 + 40
        if property_name.endswith("_CLI_LINT_MODE"):
            return section_rank * 1000 + 50
        if property_name.endswith("_CLI_EXECUTABLE"):
            return section_rank * 1000 + 60

    if section == "SECURITY":
        if property_name.endswith("_UNSECURED_ENV_VARIABLES"):
            return section_rank * 1000 + 0

    return section_rank * 1000 + 999


def write_config_json_schema(json_schema) -> None:
    # Atomic write with retry: the config schema is rewritten many times during a
    # build, and on Windows a transient lock from an editor's JSON language server
    # or antivirus can make a direct write fail with OSError [Errno 22]. Writing to
    # a sibling temp file then os.replace() keeps the target intact, and the retry
    # tolerates a brief lock on the final replace.
    tmp_path = CONFIG_JSON_SCHEMA + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as outfile:
        json.dump(json_schema, outfile, indent=2, sort_keys=True)
        outfile.write("\n")
    last_error: OSError = OSError("Failed to replace config schema after all retries")
    for attempt in range(10):
        try:
            os.replace(tmp_path, CONFIG_JSON_SCHEMA)
            return
        except OSError as error:
            last_error = error
            time.sleep(0.5)
    raise last_error


def ensure_config_schema_root_x_metadata_for_descriptors_and_linters() -> None:
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)

    props = json_schema.get("properties")
    if not isinstance(props, dict):
        logging.warning("Config schema has no root properties to enrich")
        return

    updated = False
    for prop_name, prop_schema in props.items():
        if not isinstance(prop_name, str) or not isinstance(prop_schema, dict):
            continue

        # Flag deprecated variables with the JSON Schema "deprecated" keyword so
        # editors/tools can surface them. Detection is based on the "(deprecated)"
        # title prefix added for deprecated linters and on "Deprecated:" wording.
        # Runs before the removed-linter guard below, which only skips the
        # x-metadata that removed variables have no use for.
        title = prop_schema.get("title", "")
        description = prop_schema.get("description", "")
        is_deprecated_variable = (
            isinstance(title, str) and "(deprecated)" in title.lower()
        ) or (
            isinstance(description, str)
            and description.lower().lstrip().startswith("deprecated")
        )
        if is_deprecated_variable and prop_schema.get("deprecated") is not True:
            prop_schema["deprecated"] = True
            updated = True

        if _is_removed_linter_related_variable(prop_name):
            continue

        category = _infer_config_schema_descriptor_or_linter_category(prop_name)
        if category is None:
            continue

        section = _infer_config_schema_section(prop_name)
        x_order = _infer_config_schema_x_order(prop_name, section)

        if prop_schema.get("x-category") != category:
            prop_schema["x-category"] = category
            updated = True
        if prop_schema.get("x-section") != section:
            prop_schema["x-section"] = section
            updated = True
        if prop_schema.get("x-order") != x_order:
            prop_schema["x-order"] = x_order
            updated = True

    if updated is True:
        write_config_json_schema(json_schema)


def ensure_removed_linters_flagged_in_config_schema() -> None:
    # Variables of removed linters and descriptors are never deleted from the
    # config schema, so that existing configurations keep validating. Mark them
    # as deprecated so editors and tools surface them as such.
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)

    props = json_schema.get("properties")
    updated = False
    for prop_name, prop_schema in props.items():
        if not isinstance(prop_name, str) or not isinstance(prop_schema, dict):
            continue
        title = prop_schema.get("title", "")
        if not is_removed_related_variable(prop_name):
            # A linter or descriptor can come back (see API_SPECTRAL in v10): remove the
            # deprecation flags it got while it was removed, else editors keep displaying
            # its variables as deprecated. Variables deprecated for other reasons
            # (DEFAULT_BRANCH, MULTI_STATUS…) match no live linter or descriptor and are kept
            if _infer_config_schema_descriptor_or_linter_category(prop_name) is None:
                continue
            if isinstance(title, str) and title.startswith("(deprecated) "):
                prop_schema["title"] = title.removeprefix("(deprecated) ")
                updated = True
            if prop_schema.get("deprecated") is True:
                del prop_schema["deprecated"]
                updated = True
            continue
        if isinstance(title, str) and "(deprecated)" not in title.lower():
            prop_schema["title"] = f"(deprecated) {title}"
            updated = True
        if prop_schema.get("deprecated") is not True:
            prop_schema["deprecated"] = True
            updated = True

    if updated is True:
        write_config_json_schema(json_schema)


def validate_config_schema_root_x_metadata() -> None:
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)

    props = json_schema.get("properties")
    if not isinstance(props, dict):
        logging.warning("Config schema has no root properties to validate")
        return

    required_keys = ("x-category", "x-section", "x-order")
    missing: list[tuple[str, list[str]]] = []
    for prop_name, prop_schema in props.items():
        if not isinstance(prop_name, str) or not isinstance(prop_schema, dict):
            continue

        if _is_removed_linter_related_variable(prop_name):
            continue

        missing_keys = [key for key in required_keys if key not in prop_schema]
        if missing_keys:
            missing.append((prop_name, missing_keys))

    if missing:
        logging.warning(
            "Config schema root properties missing x-metadata: %s",
            str(len(missing)),
        )
        for prop_name, missing_keys in sorted(missing, key=lambda x: x[0]):
            logging.warning("- %s: missing %s", prop_name, ", ".join(missing_keys))
        raise Exception("Config schema root properties missing x-keys")


def build_trivy_db_config_schema_variables(linter, title_prefix):
    schema_variables = []
    for variable in linter.variables:
        suffix = variable["name"].replace(f"{linter.name}_", "", 1)
        if suffix not in TRIVY_DB_SCHEMA_VARIABLE_TITLES:
            continue
        default_value = variable["default_value"]
        variable_schema = {
            "description": f"{linter.name}: {variable['description']}",
            "title": (
                f"{title_prefix}{linter.name}: "
                f"{TRIVY_DB_SCHEMA_VARIABLE_TITLES[suffix]}"
            ),
        }
        if suffix.endswith("_REPOSITORIES"):
            variable_schema["type"] = ["array", "string"]
            variable_schema["items"] = {"type": "string"}
            variable_schema["default"] = default_value.split(",")
        else:
            variable_schema["type"] = "integer"
            variable_schema["default"] = int(default_value)
        schema_variables += [[variable["name"], variable_schema]]
    return schema_variables


def add_in_config_schema_file(variables):
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)
    json_schema_props = json_schema["properties"]
    updated = False
    for key, variable in variables:
        updated = _ensure_enum_names(variable) or updated
        prev_val = json_schema_props.get(key, "")
        json_schema_props[key] = variable
        if prev_val != variable:
            updated = True
    json_schema["properties"] = json_schema_props
    updated = _ensure_enum_names(json_schema) or updated
    if updated is True:
        write_config_json_schema(json_schema)


def remove_in_config_schema_file(variables):
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)
    json_schema_props = json_schema["properties"]
    updated = False
    for variable in variables:
        prev_val = json_schema_props.get(variable, "")
        if prev_val != "":
            del json_schema_props[variable]
            updated = True
    json_schema["properties"] = json_schema_props
    if updated is True:
        write_config_json_schema(json_schema)


def copy_md_file(source_file, target_file):
    copyfile(source_file, target_file)
    source_file_formatted = (
        os.path.relpath(source_file).replace("..\\", "").replace("\\", "/")
    )
    comment = (
        f"<!-- This file has been {'@'}generated by build.sh, please don't update it, but update its source "
        f"{source_file_formatted}, then build again -->"
    )
    with open(target_file, "r+", encoding="utf-8") as f:
        content = f.read()
        f.seek(0)
        f.truncate()
        f.write(f"{comment}\n{content}")


# Introduction of the README, and description of the documentation site
def update_welcome_phrase(linters_by_type):
    welcome_phrase = (
        "**One command to lint your whole repository, for you and your coding agent.**\n\n"
        + "MegaLinter is a free and **open-source** tool, **maintained since 2020**, "
        + "that lints and formats "
        + "**code**, **IaC**, **configuration** and **scripts**, in your CI or on your machine. "
        + "Powered by [**OX Security**](https://www.ox.security/?ref=megalinter).\n\n"
        + f"Supports [**{count_active_linters(linters_by_type['language'])}** languages]"
        + f"({DOCS_URL_ROOT}/supported-linters.md#languages), "
        + f"[**{count_active_linters(linters_by_type['format'])}** formats]"
        + f"({DOCS_URL_ROOT}/supported-linters.md#formats), "
        + f"[**{count_active_linters(linters_by_type['tooling_format'])}** tooling formats]"
        + f"({DOCS_URL_ROOT}/supported-linters.md#tooling-formats), "
        + "and is **ready to use out of the box** as a GitHub Action or with any CI system. "
        + "It is **highly configurable** and **free for all uses**.\n\n"
        + "MegaLinter has **native integrations** with popular CI/CD tools, and is "
        + "**the guardrail your [coding agents](https://megalinter.io/latest/coding-agents/) need**, "
        + "checking their changes in seconds and guiding their fixes.\n\n"
    )
    # Update README.md file
    replace_in_file(
        f"{REPO_HOME}/README.md",
        "<!-- welcome-phrase-start -->",
        "<!-- welcome-phrase-end -->",
        welcome_phrase,
    )
    # Icons further down in README.md, so that the demo comes first
    replace_in_file(
        f"{REPO_HOME}/README.md",
        "<!-- logo-rows-start -->",
        "<!-- logo-rows-end -->",
        logo_rows_html(f"{DOCS_URL_ROOT}/", f"{DOCS_URL_RAW_ROOT}/"),
    )
    # Update mkdocs.yml file
    replace_in_file(
        f"{REPO_HOME}/mkdocs.yml",
        "# site_description-start",
        "# site_description-end",
        "site_description: " + md_to_text(welcome_phrase.replace("\n", "")),
    )


# Generated block of a page of /docs: the links to the files of the repository become relative
def replace_in_doc_page(page, marker, content):
    replace_in_file(
        f"{REPO_HOME}/docs/{page}.md",
        f"<!-- {marker}-start -->",
        f"<!-- {marker}-end -->",
        content.replace(DOCS_URL_ROOT + "/", ""),
    )


def logo_row_html(items, link_root, image_root, folder):
    return (
        '<div align="center">\n'
        + "\n".join(
            f'<a href="{link_root}{doc_page}"><img src="{image_root}assets/icons/{folder}/{icon}.png" '
            + f'alt="{label}" height="40" style="height:40px;vertical-align:middle;margin:4px" '
            # off-glb: the documentation lightbox would wrap the image in a second link
            + 'class="off-glb"></a>'
            for icon, label, doc_page in items
        )
        + "\n</div>\n\n"
    )


# CI integrations and coding agents: links and images absolute in the README, relative in /docs
def logo_rows_html(link_root, image_root):
    return logo_row_html(
        INTEGRATION_LOGOS, link_root, image_root, "integrations"
    ) + logo_row_html(
        [(icon, label, "coding-agents.md") for icon, label in AGENT_LOGOS],
        link_root,
        image_root,
        "agents",
    )


# Blocks of the home page (docs/index.md) that follow the linters and the integrations
def generate_home_page(linters_by_type):
    home_page = "index"
    linters_number = sum(
        count_active_linters(linters_by_type[linter_type])
        for linter_type in ["language", "format", "tooling_format", "other"]
    )
    languages_number = count_active_linters(linters_by_type["language"])
    formats_number = count_active_linters(linters_by_type["format"])
    tooling_formats_number = count_active_linters(linters_by_type["tooling_format"])
    replace_in_doc_page(
        home_page,
        "home-counts",
        f"**{linters_number} linters** for "
        f"[**{languages_number} languages**](supported-linters.md#languages), "
        f"[**{formats_number} formats**](supported-linters.md#formats) and "
        f"[**{tooling_formats_number} tooling formats**](supported-linters.md#tooling-formats), "
        "in one open-source tool. Run it in your CI, on your machine, "
        "or let your coding agent run it and fix what it finds.",
    )
    with open(f"{REPO_HOME}/docs/used-by-stats.md", "r", encoding="utf-8") as f:
        used_by_stats = f.read()
    stats = [
        ("2020", "first release, maintained ever since"),
        (str(linters_number), "linters, and your own with plugins"),
        (
            str(languages_number),
            f"languages, and {formats_number + tooling_formats_number} file formats",
        ),
        (re.search(r"pulls-([^-]+)-blue", DOCKER_PULLS_BADGE).group(1), "Docker pulls"),
    ]
    used_by_total = USED_BY_TOTAL_REGEX.search(used_by_stats)
    if used_by_total is None:
        logging.warning(
            "No Used by badge in docs/used-by-stats.md: home page figure skipped"
        )
    else:
        # Public and private repositories, but only the ones of github.com
        stats.append(
            (
                f"{int(used_by_total.group('total')):,}",
                "repositories on GitHub alone",
            )
        )
    replace_in_doc_page(
        home_page,
        "home-stats",
        '<div class="ml-stats" markdown="0">\n'
        + "\n".join(
            f'<div class="ml-stat"><strong>{value}</strong><span>{label}</span></div>'
            for value, label in stats
        )
        + "\n</div>",
    )
    replace_in_doc_page(home_page, "home-logos", logo_rows_html("", ""))
    replace_in_doc_page(home_page, "home-users", used_by_carousel_html(used_by_stats))


# Most starred repository of each organization of USED_BY_ORGANIZATIONS using MegaLinter, in the
# order of USED_BY_ORGANIZATIONS, scrolled twice in a row so the CSS animation loops without a jump
def used_by_carousel_html(used_by_stats):
    best_repos = {}
    for match in USED_BY_STATS_ROW_REGEX.finditer(used_by_stats):
        owner = match.group("owner")
        if owner in USED_BY_ORGANIZATIONS and owner not in best_repos:
            best_repos[owner] = match
    items = []
    for owner, label in USED_BY_ORGANIZATIONS.items():
        if owner not in best_repos:
            continue
        match = best_repos[owner]
        items.append(
            f'<a class="ml-user" href="{match.group("url")}" target="_blank" '
            f'title="{owner}/{match.group("repo")} ({int(match.group("stars"))} stars)">'
            f'<img src="{match.group("avatar")}?s=96&v=4" alt="" loading="lazy">'
            f"<span>{html_escape(label)}</span></a>"
        )
    track = "\n".join(items)
    return (
        '<div class="ml-users" markdown="0">\n<div class="ml-users-track">\n'
        + track
        # inert: the copy only makes the loop seamless, it is neither focused nor read
        + '\n<div class="ml-users-copy" aria-hidden="true" inert>\n'
        + track
        + "\n</div>\n</div>\n</div>"
    )


# Apply descriptor JSON Schema to every descriptor file
def validate_own_megalinter_config():
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as schema_file:
        descriptor_schema = schema_file.read()
        with open(
            OWN_MEGALINTER_CONFIG_FILE, "r", encoding="utf-8"
        ) as descriptor_file1:
            logging.info("Validating " + os.path.basename(OWN_MEGALINTER_CONFIG_FILE))
            mega_linter_config = descriptor_file1.read()
            jsonschema.validate(
                instance=yaml.safe_load(mega_linter_config),
                schema=yaml.safe_load(descriptor_schema),
            )


# Check the JSON Schemas themselves: compliance with their meta-schema, and no "$id"
# holding a JSON Pointer fragment ("#/properties/..."), which draft-07 forbids and
# strict validators reject (issue #9177)
def validate_json_schemas():
    errors = 0
    schema_files = sorted(
        glob.glob(f"{REPO_HOME}/megalinter/descriptors/schemas/*.jsonschema.json")
    )
    for schema_file in schema_files:
        logging.info("Validating " + os.path.basename(schema_file))
        with open(schema_file, "r", encoding="utf-8") as schema_file1:
            json_schema = json.load(schema_file1)
        try:
            jsonschema.Draft7Validator.check_schema(json_schema)
        except jsonschema.exceptions.SchemaError as schema_error:
            logging.error(f"{os.path.basename(schema_file)} is not a valid JSON schema")
            logging.error(f"reason: {str(schema_error)}")
            errors = errors + 1
        for invalid_id in list_json_pointer_ids(json_schema):
            logging.error(
                f"{os.path.basename(schema_file)}: invalid $id {invalid_id} "
                "(JSON Pointer fragments are not allowed in $id)"
            )
            errors = errors + 1
    if errors > 0:
        raise ValueError(
            "Errors have been found while validating JSON schemas, please check logs"
        )


def list_json_pointer_ids(node) -> list[str]:
    invalid_ids: list[str] = []
    if isinstance(node, dict):
        node_id = node.get("$id")
        if isinstance(node_id, str) and "#/" in node_id:
            invalid_ids.append(node_id)
        for value in node.values():
            invalid_ids += list_json_pointer_ids(value)
    elif isinstance(node, list):
        for item in node:
            invalid_ids += list_json_pointer_ids(item)
    return invalid_ids


# Apply descriptor JSON Schema to every descriptor file
def validate_descriptors():
    with open(DESCRIPTOR_JSON_SCHEMA, "r", encoding="utf-8") as schema_file:
        descriptor_schema = schema_file.read()
        descriptor_files = megalinter.linter_factory.list_descriptor_files()
        errors = 0
        for descriptor_file in descriptor_files:
            with open(descriptor_file, "r", encoding="utf-8") as descriptor_file1:
                logging.info("Validating " + os.path.basename(descriptor_file))
                descriptor = descriptor_file1.read()
                try:
                    jsonschema.validate(
                        instance=yaml.safe_load(descriptor),
                        schema=yaml.safe_load(descriptor_schema),
                    )
                except jsonschema.exceptions.ValidationError as validation_error:
                    logging.error(
                        f"{os.path.basename(descriptor_file)} is not compliant with JSON schema"
                    )
                    logging.error(f"reason: {str(validation_error)}")
                    errors = errors + 1
        # Shared linter definitions must be complete standalone linter definitions
        descriptor_schema_data = yaml.safe_load(descriptor_schema)
        shared_linter_schema = {
            "$schema": "http://json-schema.org/draft-07/schema",
            "definitions": descriptor_schema_data.get("definitions", {}),
            **descriptor_schema_data["properties"]["linters"]["items"],
        }
        shared_linter_files = sorted(
            glob.glob(
                f"{REPO_HOME}/megalinter/descriptors/shared/*.megalinter-linter.yml"
            )
        )
        for shared_linter_file in shared_linter_files:
            with open(shared_linter_file, "r", encoding="utf-8") as shared_file1:
                logging.info("Validating " + os.path.basename(shared_linter_file))
                try:
                    jsonschema.validate(
                        instance=yaml.safe_load(shared_file1.read()),
                        schema=shared_linter_schema,
                    )
                except jsonschema.exceptions.ValidationError as validation_error:
                    logging.error(
                        f"{os.path.basename(shared_linter_file)} is not compliant with JSON schema"
                    )
                    logging.error(f"reason: {str(validation_error)}")
                    errors = errors + 1
        if errors > 0:
            raise ValueError(
                "Errors have been found while validating descriptor YML files, please check logs"
            )


# Every linter must declare its native install on every native platform
def validate_native_install():
    _specs, native_errors = validate_all()
    for native_error in native_errors:
        logging.error(native_error)
    if len(native_errors) > 0:
        raise ValueError(
            "Errors have been found in native_install declarations, please check logs"
        )


# Every active linter must be able to output SARIF
def validate_sarif_support():
    linters = megalinter.linter_factory.list_linters_without_sarif(
        {"request_id": "build"}
    )
    for linter in linters:
        logging.error(
            f"{linter.name} can not output SARIF: declare can_output_sarif: true with "
            "cli_sarif_args, or sarif_text_regex / sarif_unified_diff / "
            "sarif_whole_output, or override convert_output_to_sarif() in its class "
            "(only a disabled linter is exempt)"
        )
    if len(linters) > 0:
        raise ValueError(
            "Errors have been found in SARIF support declarations, please check logs"
        )


# Every active linter must be able to count its errors
def validate_errors_count_support():
    linters = megalinter.linter_factory.list_linters_without_errors_count(
        {"request_id": "build"}
    )
    for linter in linters:
        logging.error(
            f"{linter.name} can not count its errors: declare cli_lint_errors_count "
            "with regex_number, regex_count or regex_sum and cli_lint_errors_regex, "
            "with sarif_conversion when the conversion to SARIF reads its default "
            "output, or with single_error when a failure has nothing to count "
            "(only a disabled linter is exempt)"
        )
    if len(linters) > 0:
        raise ValueError(
            "Errors have been found in errors count declarations, please check logs"
        )


def finalize_doc_build():
    # Copy mega-linter-runner/README.md into /docs/mega-linter-runner.md
    target_file_readme_runner = (
        f"{REPO_HOME}{os.path.sep}docs{os.path.sep}mega-linter-runner.md"
    )
    copy_md_file(
        f"{REPO_HOME}{os.path.sep}mega-linter-runner{os.path.sep}README.md",
        target_file_readme_runner,
    )
    # Update mega-linter-runner.md for online doc
    replace_in_file(
        target_file_readme_runner,
        "<!-- header-logo-start -->",
        "<!-- header-logo-end -->",
        "",
    )
    replace_in_file(
        target_file_readme_runner,
        "<!-- readme-header-start -->",
        "<!-- readme-header-end -->",
        "",
    )
    replace_in_file(
        target_file_readme_runner,
        "<!-- linters-section-start -->",
        "<!-- linters-section-end -->",
        "",
    )
    # Replace hardcoded links into relative links
    with open(target_file_readme_runner, "r+", encoding="utf-8") as f:
        content = f.read()
        f.seek(0)
        f.truncate()
        f.write(content.replace(DOCS_URL_ROOT + "/", ""))
    logging.info(f"Copied and updated {target_file_readme_runner}")


def generate_mkdocs_yml():
    logging.info("Generating mkdocs dynamic yml…")
    descriptors, linters_by_type = list_descriptors_for_build()
    process_type_mkdocs_yml(linters_by_type, "language")
    process_type_mkdocs_yml(linters_by_type, "format")
    process_type_mkdocs_yml(linters_by_type, "tooling_format")
    process_type_mkdocs_yml(linters_by_type, "other")


def process_type_mkdocs_yml(linters_by_type, type1):
    descriptor_linters = linters_by_type[type1]
    mkdocs_yml = []
    prev_lang = ""
    for linter in descriptor_linters:
        lang_lower, linter_name_lower, descriptor_label = get_linter_base_info(linter)
        # Language menu
        if prev_lang != lang_lower:
            descriptor_label = descriptor_label.replace("*", "").replace(r"\(.*\)", "")
            mkdocs_yml += [
                f'          - "{descriptor_label}":',
                f'              - "All {descriptor_label} linters": "descriptors/{lang_lower}.md"',
            ]

        prev_lang = lang_lower
        # Linters menus
        mkdocs_yml += [
            f'              - "{linter.linter_name}": "descriptors/{lang_lower}_{linter_name_lower}.md"'
        ]
    # Update mkdocs.yml file
    replace_in_file(
        f"{REPO_HOME}/mkdocs.yml",
        f"# {type1}-start",
        f"# {type1}-end",
        "\n".join(mkdocs_yml),
    )


def get_linter_doc_pages_by_key(linters):
    doc_pages = {}
    for linter in linters:
        lang_lower, linter_name_lower, _descriptor_label = get_linter_base_info(linter)
        doc_page = f"{lang_lower}_{linter_name_lower}"
        if doc_page != linter.name.lower():
            doc_pages[linter.name] = doc_page
    return doc_pages


def generate_json_schema_enums():
    # Update list of flavors in descriptor schema
    flavors = megalinter.flavor_factory.list_megalinter_flavors()
    with open(DESCRIPTOR_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)
    json_schema["definitions"]["enum_flavors"]["enum"] = ["all_flavors"] + list(
        sorted(set(list(flavors.keys())))
    )
    with open(DESCRIPTOR_JSON_SCHEMA, "w", encoding="utf-8") as outfile:
        json.dump(json_schema, outfile, indent=2, sort_keys=True)
        outfile.write("\n")
    # Update list of descriptors and linters in configuration schema
    descriptors, _linters_by_type = list_descriptors_for_build()
    linters = megalinter.linter_factory.list_all_linters({"request_id": "build"})
    with open(CONFIG_JSON_SCHEMA, "r", encoding="utf-8") as json_file:
        json_schema = json.load(json_file)
    json_schema["definitions"]["enum_descriptor_keys"]["enum"] = [
        x["descriptor_id"] for x in descriptors
    ]
    # Removed descriptors and linters: their keys stay valid so that existing
    # configurations referencing them keep validating after an upgrade
    json_schema["definitions"]["enum_descriptor_keys"]["enum"] += list(
        REMOVED_DESCRIPTORS
    )
    json_schema["definitions"]["enum_linter_keys"]["enum"] = [x.name for x in linters]
    json_schema["definitions"]["enum_linter_keys"]["enum"] += (
        list(REMOVED_LINTERS) + REMOVED_LINTER_ALIASES
    )

    # Sort:
    json_schema["definitions"]["enum_descriptor_keys"]["enum"] = sorted(
        set(json_schema["definitions"]["enum_descriptor_keys"]["enum"])
    )
    json_schema["definitions"]["enum_linter_keys"]["enum"] = sorted(
        set(json_schema["definitions"]["enum_linter_keys"]["enum"])
    )
    # Linters whose documentation page is not named after their key: mega-linter-runner
    # needs them to write links in the README of custom flavors
    json_schema["definitions"]["enum_linter_keys"]["x-doc-pages"] = (
        get_linter_doc_pages_by_key(linters)
    )
    write_config_json_schema(json_schema)
    # Also update megalinter custom flavor schema
    with open(CUSTOM_FLAVOR_JSON_SCHEMA, "r", encoding="utf-8") as json_flavor_file:
        json_flavor_schema = json.load(json_flavor_file)
    json_flavor_schema["definitions"]["enum_linter_keys"]["enum"] = json_schema[
        "definitions"
    ]["enum_linter_keys"]["enum"]
    with open(CUSTOM_FLAVOR_JSON_SCHEMA, "w", encoding="utf-8") as outfile_flavor:
        json.dump(json_flavor_schema, outfile_flavor, indent=2, sort_keys=True)
        outfile_flavor.write("\n")


# Collect linters info from linter url, later used to build link preview card within linter documentation
def collect_linter_previews():
    linters = megalinter.linter_factory.list_all_linters({"request_id": "build"})
    # Read file
    with open(LINKS_PREVIEW_FILE, "r", encoding="utf-8") as json_file:
        data = json.load(json_file)
    updated = False
    # Collect info using web_preview
    for linter in linters:
        if (
            linter.linter_name not in data
            or megalinter.config.get(None, "REFRESH_LINTER_PREVIEWS", "false") == "true"
        ):
            logging.info(
                f"Collecting link preview info for {linter.linter_name} at {linter.linter_url}"
            )
            title = None
            try:
                title, description, image = web_preview(
                    linter.linter_url, parser="html.parser", timeout=1000
                )
            except webpreview.excepts.URLUnreachable as e:
                logging.error("URLUnreachable: " + str(e))
            except Exception as e:
                logging.error(str(e))
            if title is not None:
                item = {
                    "title": megalinter.utils.clean_string(title),
                    "description": megalinter.utils.clean_string(description),
                    "image": image,
                }
                data[linter.linter_name] = item
                updated = True
    # Update file
    if updated is True:
        with open(LINKS_PREVIEW_FILE, "w", encoding="utf-8") as outfile:
            json.dump(data, outfile, indent=2, sort_keys=True)


def generate_documentation_all_linters():
    linters_raw = megalinter.linter_factory.list_all_linters(({"request_id": "build"}))
    linters = []
    with open(VERSIONS_FILE, "r", encoding="utf-8") as json_file:
        linter_versions = json.load(json_file)
    for linter in linters_raw:
        duplicates = [
            [index, dup_linter]
            for index, dup_linter in enumerate(linters)
            if dup_linter.linter_name == linter.linter_name
        ]
        if len(duplicates) == 0:
            setattr(linter, "descriptor_id_list", [linter.descriptor_id])
            linters += [linter]
        else:
            index, duplicate = duplicates[0]
            duplicate.descriptor_id_list += [linter.descriptor_id]
            duplicate.descriptor_id_list.sort()
            linters[index] = duplicate
    linters.sort(key=lambda x: x.linter_name)
    md_table_lines = []
    hearth_linters_md = []
    leave = False
    for linter in linters:
        md_status = ":white_circle:"
        # url
        url = (
            linter.linter_repo
            if hasattr(linter, "linter_repo") and linter.linter_repo is not None
            else linter.linter_url
        )
        md_url = (
            f"[Repository]({linter.linter_repo}){{target=_blank}}"
            if hasattr(linter, "linter_repo") and linter.linter_repo is not None
            else f"[Web Site]({linter.linter_url}){{target=_blank}}"
        )
        md_linter_name = strikethrough_if_disabled(
            linter, f"[**{linter.linter_name}**]({url}){{target=_blank}}"
        )
        status_icons = " ".join(get_status_icons(linter))
        if status_icons != "":
            md_linter_name = f"{md_linter_name} {status_icons}"
        # version
        linter_version = "N/A"
        if (
            linter.linter_name in linter_versions
            and linter_versions[linter.linter_name] != "0.0.0"
        ):
            linter_version = linter_versions[linter.linter_name]
        # reference on linter documentation
        if hasattr(
            linter, "linter_megalinter_ref_url"
        ) and linter.linter_megalinter_ref_url not in ["", None]:
            url = linter.linter_megalinter_ref_url
            if linter.linter_megalinter_ref_url not in ["no", "never"]:
                md_url = f"[MegaLinter reference]({linter.linter_megalinter_ref_url}){{target=_blank}}"
            if linter.linter_megalinter_ref_url == "no":
                md_status = ":no_entry_sign:"
            elif linter.linter_megalinter_ref_url == "never":
                md_status = "<!-- -->"
            elif "/pull/" in str(url):
                if url.endswith("#ok"):
                    md_status = ":love_letter:"
                else:
                    md_status = ":hammer_and_wrench:"
                md_url = f"[Pull Request]({url}){{target=_blank}}"
            else:
                md_status = ":heart:"
                hearth_linters_md += [
                    f"- [{linter.linter_name}]({linter.linter_megalinter_ref_url}){{target=_blank}}"
                ]
        # license
        with open(LICENSES_FILE, "r", encoding="utf-8") as json_file:
            linter_licenses = json.load(json_file)
            license = ""
            md_license = "<!-- -->"
            linter_license_md_file = None
            # get license from github api
            repo = get_github_repo(linter)
            if repo is not None:
                repo = linter.linter_repo.split("https://github.com/", 1)[1]
                api_github_url = f"https://api.github.com/repos/{repo}"
                api_github_headers = {"content-type": "application/json"}
                use_github_token = ""
                if "GITHUB_TOKEN" in os.environ:
                    github_token = os.environ["GITHUB_TOKEN"]
                    api_github_headers["authorization"] = f"Bearer {github_token}"
                    use_github_token = " (with GITHUB_TOKEN)"
                logging.info(
                    f"Getting license info for {api_github_url}" + use_github_token
                )
                try:
                    session = requests_retry_session()
                    r = session.get(api_github_url, headers=api_github_headers)
                except requests.exceptions.ConnectionError as e:
                    logging.warning(
                        "Connection error - Unable to get info from github api: "
                        + str(e)
                    )
                    leave = True
                    break
                except Exception as e:
                    logging.warning("Unable to update docker pull counters: " + str(e))
                    leave = True
                    break

                if r is not None:
                    # Update license key for licenses file
                    resp = r.json()
                    if resp is not None and not isinstance(resp, type(None)):
                        if (
                            "license" in resp
                            and resp["license"] is not None
                            and "spdx_id" in resp["license"]
                        ):
                            license = (
                                resp["license"]["spdx_id"]
                                if resp["license"]["spdx_id"] != "NOASSERTION"
                                else (
                                    resp["license"]["name"]
                                    if "name" in resp["license"]
                                    else (
                                        resp["license"]["key"]
                                        if "key" in resp["license"]
                                        else ""
                                    )
                                )
                            )
                            if license != "":
                                linter_licenses[linter.linter_name] = license
                    # Fetch and update license file if not in repo
                    linter_license_md_file = (
                        f"{REPO_HOME}/docs/licenses/{linter.linter_name}.md"
                    )
                    if not os.path.isfile(linter_license_md_file):
                        api_github_license_url = api_github_url + "/license"
                        r_license = session.get(
                            api_github_license_url, headers=api_github_headers
                        )
                        if r_license is not None:
                            resp_license = r_license.json()
                            if "download_url" in resp_license:
                                license_downloaded = session.get(
                                    resp_license["download_url"],
                                    headers=api_github_headers,
                                )
                                with open(
                                    linter_license_md_file, "w", encoding="utf-8"
                                ) as license_out_file:
                                    license_header = (
                                        "---\n"
                                        f"title: License info for {linter.linter_name} within MegaLinter\n"
                                        "search:\n"
                                        "  exclude: true\n"
                                        "---\n"
                                    )
                                    license_out_file.write(
                                        license_header + license_downloaded.text
                                    )
                                    logging.info(
                                        f"Copied license of {linter.linter_name} in {linter_license_md_file}"
                                    )
                            else:
                                logging.warning(
                                    f"WARNING: No download_url returned in {api_github_license_url}"
                                )

            # get license from descriptor
            if (
                (license is None or license == "" or license == "Other")
                and hasattr(linter, "linter_spdx_license")
                and linter.linter_spdx_license is not None
            ):
                license = linter.linter_spdx_license
            # get license from licenses file
            if license == "" and linter.linter_name in linter_licenses:
                license = linter_licenses[linter.linter_name]
            # build md_license
            if license != "":
                if linter_license_md_file is not None:
                    license_doc_url = f"licenses/{linter.linter_name}.md"
                    md_license = f"[{license}]({license_doc_url})"
                else:
                    md_license = license
        # Update licenses file
        with open(LICENSES_FILE, "w", encoding="utf-8") as outfile:
            json.dump(linter_licenses, outfile, indent=4, sort_keys=True)
        # popularity
        md_popularity = "<!-- -->"
        repo = get_github_repo(linter)
        if repo is not None:
            md_popularity = (
                f"[![GitHub stars](https://img.shields.io/github/stars/{repo}?cacheSeconds=3600)]"
                f"(https://github.com/{repo}){{target=_blank}}"
            )
        supported_platforms = []
        # supported platforms
        if (
            hasattr(linter, "supported_platforms")
            and "platform" in linter.supported_platforms
        ):
            supported_platforms += linter.supported_platforms["platform"]
        linter_doc_links = []
        for descriptor_id in linter.descriptor_id_list:
            linter_doc_url = f"descriptors/{descriptor_id.lower()}_{linter.linter_name.lower().replace('-', '_')}.md"
            link = f"[{descriptor_id}]({doc_url(linter_doc_url)})"
            linter_doc_links += [link]
        md_table_line = [
            md_linter_name,
            "<br/> ".join(supported_platforms),
            linter_version,
            md_license,
            md_popularity,
            "<br/> ".join(linter_doc_links),
            md_status,
            md_url,
        ]
        md_table_lines += [md_table_line]

    if leave is True:
        logging.warning("Error during process: Don't regenerate list of linters")
        return

    # Write referring linters in the articles page
    hearth_linters_md_str = "\n".join(hearth_linters_md)
    replace_in_doc_page("articles", "referring-linters", hearth_linters_md_str)

    # Write in file
    with open(REPO_HOME + "/docs/all_linters.md", "w", encoding="utf-8") as outfile:
        outfile.write(
            f"<!-- This file has been automatically {'@'}generated by build.py"
            " (generate_documentation_all_linters method) -->\n"
        )
        outfile.write("<!-- markdownlint-disable -->\n\n")
        outfile.write("# References\n\n")
        outfile.write(
            "| Linter | Supported Platforms | Version | License | Popularity | Descriptors | Ref | URL |\n"
        )
        outfile.write(
            "| :----  | :-----: | :-----: | :-----: | :-----: | :---------  | :--------------: | :-: |\n"
        )
        for md_table_line in md_table_lines:
            outfile.write("| %s |\n" % " | ".join(md_table_line))


# Generate the page listing linters and descriptors removed from MegaLinter
def generate_documentation_removed_linters():
    logging.info("Generating removed linters documentation…")

    def sort_key(item):
        _key, info = item
        return [-int(part) for part in info["removed_in"].split(".")]

    def build_table(entries, first_column):
        table_lines = [
            f"| {first_column} | Removed in | Replacement | Reason |",
            "| :--- | :---: | :--- | :--- |",
        ]
        for key, info in entries:
            replacement = info["replacement"]
            replacement_cell = f"`{replacement}`" if replacement else "None"
            table_lines += [
                f"| `{key}` | v{info['removed_in']} | {replacement_cell} "
                f"| {info['reason']} |"
            ]
        return table_lines

    doc_md = [
        f"<!-- This file has been automatically {'@'}generated by build.py"
        " (generate_documentation_removed_linters method) -->",
        "",
        "# Removed linters",
        "",
        "Linters and descriptors listed on this page have been removed from"
        " MegaLinter in a major version.",
        "",
        "Their configuration variables remain valid in the"
        " [configuration JSON schema](https://github.com/oxsecurity/megalinter"
        "/blob/main/megalinter/descriptors/schemas"
        "/megalinter-configuration.jsonschema.json)"
        " (flagged as deprecated), so an existing `.mega-linter.yml` keeps"
        " validating after an upgrade. They are simply ignored at runtime, and"
        " MegaLinter displays a notice listing the removed items it found in"
        " your configuration.",
        "",
        "## Removed linters",
        "",
    ]
    doc_md += build_table(sorted(REMOVED_LINTERS.items(), key=sort_key), "Linter")
    doc_md += [
        "",
        "## Removed descriptors",
        "",
    ]
    doc_md += build_table(
        sorted(REMOVED_DESCRIPTORS.items(), key=sort_key), "Descriptor"
    )
    doc_md += [""]

    with open(f"{REPO_HOME}/docs/removed-linters.md", "w", encoding="utf-8") as outfile:
        outfile.write("\n".join(doc_md))


# Generate page of MegaLinter public repositories users
def generate_documentation_all_users():
    with open(USERS_FILE, "r", encoding="utf-8") as json_file:
        megalinter_users = json.load(json_file)
    repositories = megalinter_users["repositories"]
    linter_doc_md = [
        "# They use MegaLinter",
        "",
        "Here is a non-exhaustive list of open-source projects that use Megalinter",
        "",
        "According to posted issues, there are many more private and self-hosted "
        "repos using MegaLinter but as we don't track them I can't provide a list :)",
        "",
    ]
    for repo in repositories:
        if "info" in repo:
            repo_full = repo["info"]["full_name"]
        elif "repo_url" in repo and "https://github.com/" in repo["repo_url"]:
            repo_full = repo["repo_url"].replace("https://github.com/", "")
        else:
            continue
        repo_owner, _, repo_name = repo_full.strip("/").partition("/")
        repo_name = repo_name.split("/")[0]
        # pylint: disable=no-member
        linter_doc_md += [
            f"[![{repo_full} - GitHub]("
            "https://github-stats-extended.vercel.app/api/pin/"
            f"?username={repo_owner}&repo={repo_name}&show_owner=true)]"
            f"(https://github.com/{repo_full}){{target=_blank}}",
        ]
        # pylint: enable=no-member
    Path(f"{REPO_HOME}/docs/all_users.md").write_text(
        "\n".join(linter_doc_md) + "\n", encoding="utf-8"
    )
    logging.info(f"Generated {REPO_HOME}/docs/all_users.md")


def linter_is_disabled(linter):
    return (hasattr(linter, "get") and linter.get("disabled") is True) or (
        hasattr(linter, "disabled") and linter.disabled is True
    )


def linter_is_deprecated(linter):
    return (hasattr(linter, "get") and linter.get("deprecated") is True) or (
        hasattr(linter, "deprecated") and linter.deprecated is True
    )


def get_linter_status_reason(linter, *attrs):
    for attr in attrs:
        val = linter.get(attr) if hasattr(linter, "get") else None
        if not val and hasattr(linter, attr):
            val = getattr(linter, attr)
        if val:
            return str(val)
    return ""


def html_attr_escape(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# Hover-tooltip icons flagging disabled / deprecated linters, usable both in the
# per-linter doc pages and in the pages listing linters (README, supported-linters,
# all_linters). The reason is shown as a native browser tooltip on hover.
def get_status_icons(linter):
    icons = []
    if linter_is_disabled(linter):
        reason = (
            get_linter_status_reason(linter, "disabled_reason")
            or "This linter is disabled in this version"
        )
        icons += [f'<span title="Disabled: {html_attr_escape(reason)}">🚫</span>']
    if linter_is_deprecated(linter):
        reason = (
            get_linter_status_reason(
                linter, "deprecated_description", "deprecated_reason"
            )
            or "This linter is deprecated"
        )
        icons += [f'<span title="Deprecated: {html_attr_escape(reason)}">⚠️</span>']
    return icons


# Strike through the linter name in listing pages when the linter is disabled
def strikethrough_if_disabled(linter, md_text):
    return f"<s>{md_text}</s>" if linter_is_disabled(linter) else md_text


# Count linters, excluding disabled ones (they are not shipped in any flavor)
def count_active_linters(linters):
    return len([linter for linter in linters if not linter_is_disabled(linter)])


def get_badges(
    linter,
    show_last_release=False,
    show_last_commit=False,
    show_commits_activity=False,
    show_contributors=False,
    show_downgraded_version=False,
):
    badges = []
    repo = get_github_repo(linter)

    # Disabled / deprecated status icons carry the reason as a hover tooltip
    badges += get_status_icons(linter)
    if (
        show_downgraded_version
        and (hasattr(linter, "get") and linter.get("downgraded_version") is True)
        or (hasattr(linter, "downgraded_version") and linter.downgraded_version is True)
    ):
        badges += [
            "![downgraded version](https://shields.io/badge/-downgraded%20version-orange)"
        ]
    if repo is not None:
        badges += [
            f"[![GitHub stars](https://img.shields.io/github/stars/{repo}?cacheSeconds=3600)]"
            f"(https://github.com/{repo})"
        ]
    if (hasattr(linter, "get") and linter.get("is_formatter") is True) or (
        hasattr(linter, "is_formatter") and linter.is_formatter is True
    ):
        badges += ["![formatter](https://shields.io/badge/-format-yellow)"]
    elif (
        hasattr(linter, "get") and linter.get("cli_lint_fix_arg_name") is not None
    ) or (
        hasattr(linter, "cli_lint_fix_arg_name")
        and linter.cli_lint_fix_arg_name is not None
    ):
        badges += ["![autofix](https://shields.io/badge/-autofix-green)"]
    if (hasattr(linter, "get") and linter.get("can_output_sarif") is True) or (
        hasattr(linter, "can_output_sarif") and linter.can_output_sarif is True
    ):
        badges += ["![sarif](https://shields.io/badge/-SARIF-orange)"]

    if show_last_release and repo is not None:
        badges += [
            f"[![GitHub release (latest SemVer)](https://img.shields.io/github/v/release/{repo}?sort=semver)]"
            f"(https://github.com/{repo}/releases)"
        ]
    if show_last_commit and repo is not None:
        badges += [
            f"[![GitHub last commit](https://img.shields.io/github/last-commit/{repo})]"
            f"(https://github.com/{repo}/commits)"
        ]
    if show_commits_activity and repo is not None:
        badges += [
            f"[![GitHub commit activity](https://img.shields.io/github/commit-activity/y/{repo})]"
            f"(https://github.com/{repo}/graphs/commit-activity/)"
        ]
    if show_contributors and repo is not None:
        badges += [
            f"[![GitHub contributors](https://img.shields.io/github/contributors/{repo})]"
            f"(https://github.com/{repo}/graphs/contributors/)"
        ]
    return badges


# get github repo info using api
def get_github_repo_info(repo):
    api_github_url = f"https://api.github.com/repos/{repo}"
    api_github_headers = {"content-type": "application/json"}
    if "GITHUB_TOKEN" in os.environ:
        github_token = os.environ["GITHUB_TOKEN"]
        api_github_headers["authorization"] = f"Bearer {github_token}"
    logging.info(f"Getting repo info for {api_github_url}")
    session = requests_retry_session()
    r = session.get(api_github_url, headers=api_github_headers)
    if r is not None:
        # Update license key for licenses file
        resp = r.json()
        if resp is not None and not isinstance(resp, type(None)):
            return resp
    return {}


# Refresh github users info
def refresh_users_info():
    with open(USERS_FILE, "r", encoding="utf-8") as json_file:
        megalinter_users = json.load(json_file)
    repositories = megalinter_users["repositories"]
    updated_repositories = []
    for repo_item in repositories:
        # get stargazers from github api
        if repo_item["repo_url"] and repo_item["repo_url"].startswith(
            "https://github.com"
        ):
            repo = repo_item["repo_url"].split("https://github.com/", 1)[1]
            resp = get_github_repo_info(repo)
            if "stargazers_count" in resp:
                repo_item["stargazers"] = resp["stargazers_count"]
                repo_item["info"] = resp
        updated_repositories += [repo_item]
    updated_repositories.sort(
        key=lambda x: x["stargazers"] if "stargazers" in x else 0, reverse=True
    )
    megalinter_users["repositories"] = updated_repositories
    with open(USERS_FILE, "w", encoding="utf-8") as outfile:
        json.dump(megalinter_users, outfile, indent=4, sort_keys=True)
        outfile.write("\n")


def get_github_repo(linter):
    if (
        hasattr(linter, "get")
        and linter.get("linter_repo") is not None
        and linter.get("linter_repo").startswith("https://github.com")
    ):
        repo = linter.get("linter_repo").split("https://github.com/", 1)[1]
        return repo
    elif (
        hasattr(linter, "linter_repo")
        and linter.linter_repo is not None
        and linter.linter_repo.startswith("https://github.com")
    ):
        repo = linter.linter_repo.split("https://github.com/", 1)[1]
        return repo
    return None


def manage_output_variables():
    if os.environ.get("UPGRADE_LINTERS_VERSION", "") == "true":
        updated_files = megalinter.utils.list_updated_files("..")
        updated_versions = 0
        for updated_file in updated_files:
            updated_file_clean = megalinter.utils.normalize_log_string(updated_file)
            if os.path.basename(updated_file_clean) == "linter-versions.json":
                updated_versions = 1
                break
        if updated_versions == 1:
            if "GITHUB_OUTPUT" in os.environ:
                github_output_file = os.environ["GITHUB_OUTPUT"]
                if not os.path.isfile(github_output_file):
                    github_output_file = github_output_file.replace(
                        "/home/runner/work/_temp/_runner_file_commands",
                        "/github/file_commands",
                    )
                with open(github_output_file, "a", encoding="utf-8") as output_stream:
                    output_stream.write("has_updated_versions=1\n")


def reformat_markdown_tables():
    logging.info("Formatting markdown tables…")
    # Call markdown-table-formatter with the list of files
    if sys.platform == "win32":
        format_md_tables_command = ["bash", "format-tables.sh"]
    else:
        format_md_tables_command = ["./format-tables.sh"]
    cwd = os.getcwd() + "/.automation"
    logging.info("Running command: " + str(format_md_tables_command) + f" in cwd {cwd}")
    process = subprocess.run(
        format_md_tables_command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        cwd=cwd,
        shell=True,
        executable=None if sys.platform == "win32" else which("bash"),
    )
    stdout = utils.clean_string(process.stdout)
    logging.info(f"Format table results: ({process.returncode})\n" + stdout)


def generate_json_schema_docs():
    logging.info("Generating json schema html docs…")
    if sys.platform == "win32":
        generate_json_schema_docs_command = ["bash", "build_schemas_doc.sh"]
    else:
        generate_json_schema_docs_command = ["./build_schemas_doc.sh"]
    cwd = os.getcwd() + "/.automation"
    logging.info(
        "Running command: " + str(generate_json_schema_docs_command) + f" in cwd {cwd}"
    )
    process = subprocess.run(
        generate_json_schema_docs_command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        cwd=cwd,
        shell=True,
        executable=None if sys.platform == "win32" else which("bash"),
    )
    stdout = utils.clean_string(process.stdout)
    logging.info(
        f"Generate json schema docs results: ({process.returncode})\n" + stdout
    )


# The native pre-commit hooks of a release run that version of mega-linter-runner (installed
# once by pre-commit) and of MegaLinter: `rev: vX.Y.Z` gives the same results everywhere
def pin_native_pre_commit_hooks(version):
    hooks_file = f"{REPO_HOME}/.pre-commit-hooks.yaml"
    content = Path(hooks_file).read_text(encoding="utf-8")
    pinned = re.sub(
        r"mega-linter-runner@(beta|\d+\.\d+\.\d+)",
        f"mega-linter-runner@{version}",
        content,
    )
    pinned = re.sub(
        r"(--release(?:\n\s+- |\s+))(beta|\d+\.\d+\.\d+)", rf"\g<1>{version}", pinned
    )
    Path(hooks_file).write_text(pinned, encoding="utf-8", newline="\n")


def generate_version():
    # npm version
    logging.info("Updating npm package version…")
    cwd_to_use = os.getcwd() + "/mega-linter-runner"
    process = subprocess.run(
        [
            "npm",
            "version",
            "--newversion",
            RELEASE_TAG,
            "-no-git-tag-version",
            "--no-commit-hooks",
        ],
        stdout=subprocess.PIPE,
        universal_newlines=True,
        cwd=cwd_to_use,
        shell=True,
    )
    print(process.stdout)
    print(process.stderr)
    # Update python project version:
    process = subprocess.run(
        ["hatch", "version", RELEASE_TAG],
        stdout=subprocess.PIPE,
        text=True,
        shell=True,
        check=True,
    )
    pin_native_pre_commit_hooks(VERSION)
    # Update changelog
    if UPDATE_CHANGELOG is True:
        changelog_file = f"{REPO_HOME}/CHANGELOG.md"
        changelog_content = Path(changelog_file).read_text(encoding="utf-8")
        changelog_content = changelog_content.replace(
            "<!-- linter-versions-end -->", ""
        )
        new_release_lines = [
            "," "<!-- unreleased-content-marker -->",
            "",
            "- Linter versions upgrades",
            "<!-- linter-versions-end -->",
            "",
            f"## [{RELEASE_TAG}] - {datetime.today().strftime('%Y-%m-%d')}",
        ]
        changelog_content = changelog_content.replace(
            "<!-- unreleased-content-marker -->", "\n".join(new_release_lines)
        )
        Path(changelog_file).write_text(changelog_content, encoding="utf-8")

    # git add , commit & tag
    repo = git.Repo(os.getcwd())
    repo.git.add(update=True)
    # add(update=True) stages tracked files only, so a page generated for the first
    # time (the license page of a new linter, a new descriptor doc…) silently missed
    # every release and ended up as a dead link on megalinter.io. Stage the untracked
    # files of the generated folders too (untracked_files already honors .gitignore).
    generated_dirs = (
        "docs/",
        "linters/",
        "flavors/",
        "skills/",
        ".automation/generated/",
    )
    new_generated_files = [
        file for file in repo.untracked_files if file.startswith(generated_dirs)
    ]
    if len(new_generated_files) > 0:
        logging.info("Staging newly generated files: " + ", ".join(new_generated_files))
        repo.git.add("--", *new_generated_files)
    repo.git.commit("-m", "Release MegaLinter " + RELEASE_TAG)
    repo.create_tag(RELEASE_TAG)


# The auto-update pull request is the only one that commits a recalculated page: its commit date
# is the date of the last refresh, whatever other commits (formatters, fixes) touched the file.
# A shallow clone without such a commit returns False, like a page never refreshed
def dependents_info_is_fresh() -> bool:
    try:
        last_refresh = git.Repo(REPO_HOME).git.log(
            "-1",
            "--format=%ct",
            "--grep=^\\[automation\\] Auto-update linters",
            "--",
            "docs/used-by-stats.md",
        )
    except git.GitError as e:
        logging.warning(f"Unable to read the last dependents info refresh: {e}")
        return False
    if last_refresh.strip() == "":
        logging.info("No previous dependents info refresh found: recalculating")
        return False
    age_days = (time.time() - int(last_refresh)) / 86400
    if age_days >= DEPENDENTS_MAX_AGE_DAYS:
        logging.info(
            f"Dependents info refreshed {age_days:.1f} days ago (>= {DEPENDENTS_MAX_AGE_DAYS}): recalculating"
        )
        return False
    logging.info(
        f"Dependents info refreshed {age_days:.1f} days ago (< {DEPENDENTS_MAX_AGE_DAYS}): skipping the recalculation"
    )
    return True


def update_dependents_info():
    logging.info("Updating dependents info…")
    command = [
        "github-dependents-info",
        "--repo",
        "oxsecurity/megalinter",
        "--markdownfile",
        "./docs/used-by-stats.md",
        "--badgemarkdownfile",
        "README.md",
        "--mergepackages",
        "--sort",
        "stars",
        "--verbose",
    ]
    logging.info("Running command: " + " ".join(command))
    os.system(" ".join(command))
    insert_docker_pulls_graph_in_dependents_page()


def insert_docker_pulls_graph_in_dependents_page():
    # The generated page is overwritten by github-dependents-info: re-insert
    # the Docker pulls graph below the header badges, before the repos table
    dependents_file = f"{REPO_HOME}/docs/used-by-stats.md"
    graph_block = (
        "MegaLinter Docker images are pulled "
        "**hundreds of thousands of times every month**:\n\n"
        "![MegaLinter Docker pulls per month]"
        "(assets/images/docker-pulls-monthly.svg)\n\n"
    )
    with open(dependents_file, "r", encoding="utf-8") as f:
        content = f.read()
    if "docker-pulls-monthly.svg" not in content and "| Repository" in content:
        content = content.replace("| Repository", graph_block + "| Repository", 1)
        with open(dependents_file, "w", encoding="utf-8") as f:
            f.write(content)


def update_workflow_linters(file_path, linters):
    with open(file_path, "r", encoding="utf-8") as f:
        file_content = f.read()
        file_content = re.sub(
            r"(linter:\s+\[\s*)([^\[\]]*?)(\s*\])",
            rf"\1{re.escape(linters).replace(chr(92), '').strip()}\3",
            file_content,
        )

    with open(file_path, "w") as f:
        f.write(file_content)


def generate_custom_flavor():
    megalinter_dir = (
        "/megalinter-builder"
        if os.path.isdir("/megalinter-builder")
        else f"{REPO_HOME}/.automation/test"
    )
    work_dir = (
        "/github/workspace" if os.path.isdir("/github/workspace") else megalinter_dir
    )
    reports_dir = (
        f"{work_dir}/megalinter-reports"
        if work_dir == "/github/workspace"
        else f"{REPO_HOME}/megalinter-reports"
    )
    flavor_file = f"{work_dir}/megalinter-custom-flavor.yml"
    with open(flavor_file, "r", encoding="utf-8") as f:
        flavor_info = yaml.safe_load(f)
        flavor_info["strict"] = True
    logging.info(f"Generating custom flavor from {flavor_file} in {megalinter_dir}")
    dockerfile_tmp = generate_flavor("CUSTOM", flavor_info)
    dockerfile = f"{megalinter_dir}/Dockerfile-megalinter-custom"
    copyfile(dockerfile_tmp, dockerfile)
    # Copy to reports dir
    if not os.path.isdir(reports_dir):
        os.makedirs(reports_dir, exist_ok=True)
    shutil.copyfile(dockerfile, f"{reports_dir}/Dockerfile-megalinter-custom")
    # Delete folder containing dockerfile if runned locally
    dockerfile_tmp_dir = os.path.dirname(dockerfile_tmp)
    if os.path.isdir(dockerfile_tmp_dir) and "/.automation/test" in work_dir:
        logging.info(
            f"Deleting folder {dockerfile_tmp_dir} containing custom flavor dockerfile"
        )
        shutil.rmtree(dockerfile_tmp_dir, ignore_errors=True)
    # Display dockerfile content in log
    dockerfile_content = Path(dockerfile).read_text(encoding="utf-8")
    logging.info(f"Generated custom flavor dockerfile:\n\n{dockerfile_content}\n")
    return dockerfile


def build_custom_flavor(dockerfile):
    logging.info("Building custom flavor docker image…")
    work_dir = (
        "/megalinter-builder" if os.path.isdir("/megalinter-builder") else REPO_HOME
    )
    platform = os.getenv("CUSTOM_FLAVOR_PLATFORM", "linux/amd64")
    tag_id = os.getenv("CUSTOM_FLAVOR_BUILD_REPO", "megalinter-custom").replace(
        "/", "_"
    )
    command = [
        "docker",
        "buildx",
        "build",
        "--platform",
        platform,
        "-t",
        tag_id,
        "-f",
        dockerfile,
        "--secret",
        "id=GITHUB_TOKEN",
    ]
    trivy_db_repository = os.getenv("TRIVY_DB_REPOSITORY", "")
    if trivy_db_repository != "":
        command += ["--build-arg", f"TRIVY_DB_REPOSITORY={trivy_db_repository}"]
    command += [work_dir]
    logging.info("Platforms to build on: " + platform)
    logging.info("Running command: " + " ".join(command))
    process = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    stdout = utils.clean_string(process.stdout)
    logging.info(f"Build custom flavor results: ({process.returncode})\n" + stdout)
    if process.returncode != 0:
        logging.error("Custom flavor docker image build failed")
        sys.exit(process.returncode)


if __name__ == "__main__":
    logging_format = (
        "[%(levelname)s] %(message)s"
        if "CI" in os.environ
        else "%(asctime)s [%(levelname)s] %(message)s"
    )
    try:
        logging.basicConfig(
            force=True,
            level=logging.INFO,
            format=logging_format,
            handlers=[logging.StreamHandler(sys.stdout)],
        )
    except ValueError:
        logging.basicConfig(
            level=logging.INFO,
            format=logging_format,
            handlers=[logging.StreamHandler(sys.stdout)],
        )
    config.init_config("build")
    if CUSTOM_FLAVOR is True:
        dockerfile = generate_custom_flavor()
        build_custom_flavor(dockerfile)
    else:
        # noinspection PyTypeChecker
        collect_linter_previews()
        generate_json_schema_enums()
        ensure_removed_linters_flagged_in_config_schema()
        generate_documentation_removed_linters()
        validate_descriptors()
        validate_native_install()
        validate_sarif_support()
        validate_errors_count_support()
        if UPDATE_DEPENDENTS is True:
            if FORCE_UPDATE_DEPENDENTS is True:
                logging.info(
                    "Dependents info refresh forced by FORCE_UPDATE_DEPENDENTS"
                )
                update_dependents_info()
            elif dependents_info_is_fresh() is False:
                update_dependents_info()
        update_renovate_alpine_branch()
        generate_all_flavors()
        generate_linter_dockerfiles()
        generate_linters_ci_map()
        generate_linter_test_classes()
        if UPDATE_DOC is True:
            logging.info("Running documentation generators…")
            from vendor_betterleaks_ruleset import vendor as vendor_betterleaks_ruleset

            vendor_betterleaks_ruleset()
            # refresh_users_info() # deprecated since now we use github-dependents-info
            generate_documentation()
            generate_agent_skills_fix_files()
            ensure_config_schema_root_x_metadata_for_descriptors_and_linters()
            validate_config_schema_root_x_metadata()
            generate_documentation_all_linters()
            # generate_documentation_all_users() # deprecated since now we use github-dependents-info
            generate_mkdocs_yml()
            generate_json_schema_docs()
        sync_agent_plugin_manifests()
        validate_own_megalinter_config()
        validate_json_schemas()
        manage_output_variables()
        reformat_markdown_tables()
        from generate_runner_vars import generate as generate_runner_vars

        generate_runner_vars()
        from generate_llms_txt import generate as generate_llms_txt

        generate_llms_txt()
        if RELEASE is True:
            generate_version()
