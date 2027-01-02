#!/usr/bin/env python3
"""
Collect Docker image download counts from all registries and update flavors-stats.json.

Sources:
  - ghcr.io  : page of each package on GitHub (its API does not give the downloads)
  - Docker Hub: public REST API (legacy images that migrated from Docker Hub)

Usage:
    python .automation/docker_stats.py
"""

import json
import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import requests
import urllib3
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import megalinter.flavor_factory  # noqa: E402
from megalinter.constants import (  # noqa: E402
    DOCKER_PACKAGES_ROOT_URL,
    ML_DOCKER_IMAGE,
    ML_DOCKER_IMAGE_LEGACY,
    ML_DOCKER_IMAGE_LEGACY_V5,
    ML_DOCKER_NAME,
    ML_REPO_NAME,
    ML_REPO_OWNER,
)

REPO_HOME = os.path.dirname(os.path.abspath(__file__)) + os.path.sep + ".."
DOCKER_STATS_FILE = REPO_HOME + "/.automation/generated/flavors-stats.json"
LINTERS_MATRIX_FILE = REPO_HOME + "/.automation/generated/linters_matrix.json"

GITHUB_PACKAGES_HTML_URL = (
    f"https://github.com/{ML_REPO_OWNER}/{ML_REPO_NAME}/pkgs/container"
)

DOCKER_HUB_NAMESPACES = [
    image.split("/", maxsplit=1)[0]
    for image in [ML_DOCKER_IMAGE, ML_DOCKER_IMAGE_LEGACY, ML_DOCKER_IMAGE_LEGACY_V5]
]
# Pages of packages read at the same time on GitHub
MAX_PARALLEL_REQUESTS = 8

# Honour PYTHONHTTPSVERIFY=0 for corporate proxies that do SSL inspection.
# requests does not read this flag on its own (only urllib does).
_SSL_VERIFY: bool = os.environ.get("PYTHONHTTPSVERIFY", "1") != "0"
if not _SSL_VERIFY:
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _retry_session() -> requests.Session:
    session = requests.Session()
    session.verify = _SSL_VERIFY
    retry = Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 504])
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=MAX_PARALLEL_REQUESTS)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def number_human_format(num, round_to=1):
    magnitude = 0
    while abs(num) >= 1000:
        magnitude += 1
        num = round(num / 1000.0, round_to)
    return "{:.{}f}{}".format(
        round(num, round_to), round_to, ["", "k", "M", "G", "T", "P"][magnitude]
    )


def keep_one_stat_by_day(flavor_stats):
    filtered = []
    prev_date = date.min
    for [count_date_iso, count] in flavor_stats:
        count_date = datetime.fromisoformat(count_date_iso).date()
        if count_date == prev_date:
            filtered.pop()
        filtered.append([count_date_iso, count])
        prev_date = count_date
    return filtered


# ---------------------------------------------------------------------------
# ghcr.io download counts
# ---------------------------------------------------------------------------


def _fetch_ghcr_download_count(
    session: requests.Session, package_name: str
) -> int | None:
    resp = session.get(
        f"{GITHUB_PACKAGES_HTML_URL}/{package_name}",
        headers={"Accept": "text/html"},
        timeout=30,
    )
    # Image not published yet
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    # HTML contains:  Total downloads</span>
    #                   <h3 title="1234567">1.2M</h3>
    match = re.search(
        r'Total downloads</span>\s*<h3[^>]*title="([\d,]+)"',
        resp.text,
    )
    # Counting 0 would replace every counter by a wrong one when GitHub changes its pages
    if match is None:
        raise ValueError(f"Download count not found in the page of {package_name}")
    return int(match.group(1).replace(",", ""))


# ---------------------------------------------------------------------------
# Docker Hub download counts (legacy images)
# ---------------------------------------------------------------------------


# One request by image would exceed the 180 requests by minute of Docker Hub. Anonymous requests
# can read the first 100 repositories only, so they are read from both ends of the list, then
# one by one for the images that are still missing
def _fetch_dockerhub_download_counts(
    session: requests.Session, namespace: str, images: list[str]
) -> dict[str, int]:
    counts = {}
    repositories_number = 0
    for ordering in ["name", "-name"]:
        resp = session.get(
            f"{DOCKER_PACKAGES_ROOT_URL}/{namespace}/",
            params={"page_size": 100, "ordering": ordering},
            timeout=30,
        )
        resp.raise_for_status()
        page = resp.json()
        repositories_number = page["count"]
        for repository in page["results"]:
            counts[f"{namespace}/{repository['name']}"] = repository["pull_count"]
    if len(counts) < repositories_number:
        for image in images:
            if image not in counts:
                resp = session.get(f"{DOCKER_PACKAGES_ROOT_URL}/{image}", timeout=30)
                # Never published on Docker Hub
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                counts[image] = resp.json()["pull_count"]
    return counts


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------


def list_standalone_linter_ids() -> list:
    with open(LINTERS_MATRIX_FILE, "r", encoding="utf-8") as f:
        linters_matrix = json.load(f)
    linter_ids = set()
    for platform_linters in linters_matrix.values():
        linter_ids.update(platform_linters)
    return sorted(linter_ids)


# ghcr.io package and Docker Hub images of each key of flavors-stats.json
def list_images_by_stat_key() -> dict[str, tuple[str, list[str]]]:
    images = {}
    for flavor_id in ["all", *megalinter.flavor_factory.get_all_flavors()]:
        suffix = "" if flavor_id == "all" else f"-{flavor_id}"
        images[flavor_id] = (
            f"{ML_DOCKER_NAME}{suffix}",
            [
                f"{ML_DOCKER_IMAGE}{suffix}",
                f"{ML_DOCKER_IMAGE_LEGACY}{suffix}",
                f"{ML_DOCKER_IMAGE_LEGACY_V5}{suffix}",
            ],
        )
    # Standalone single-linter images (megalinter-only-<linter>)
    for linter_id in list_standalone_linter_ids():
        images[f"only-{linter_id}"] = (
            f"{ML_DOCKER_NAME}-only-{linter_id}",
            [f"{ML_DOCKER_IMAGE}-only-{linter_id}"],
        )
    return images


def update_docker_pulls_counter():
    logging.info("Fetching docker pull counters on flavors and standalone images")
    total_count = 0
    images_by_stat_key = list_images_by_stat_key()

    with open(DOCKER_STATS_FILE, "r", encoding="utf-8") as f:
        docker_stats = json.load(f)

    now_str = datetime.now().replace(microsecond=0).isoformat()

    with (
        _retry_session() as session,
        ThreadPoolExecutor(max_workers=MAX_PARALLEL_REQUESTS) as executor,
    ):
        dockerhub_counts = {}
        for namespace in DOCKER_HUB_NAMESPACES:
            namespace_images = [
                image
                for _package_name, images in images_by_stat_key.values()
                for image in images
                if image.startswith(f"{namespace}/")
            ]
            dockerhub_counts |= _fetch_dockerhub_download_counts(
                session, namespace, namespace_images
            )
        # An error stops the update: the previous counters are better than wrong ones
        ghcr_counts = executor.map(
            lambda images: _fetch_ghcr_download_count(session, images[0]),
            images_by_stat_key.values(),
        )
        for (stat_key, (package_name, dockerhub_images)), ghcr_count in zip(
            images_by_stat_key.items(), ghcr_counts, strict=True
        ):
            if ghcr_count is None:
                logging.warning(f"Image not published on GitHub: {package_name}")
                ghcr_count = 0
            dockerhub_count = sum(
                dockerhub_counts.get(image, 0) for image in dockerhub_images
            )
            count = ghcr_count + dockerhub_count
            logging.info(
                f"- docker pulls for {stat_key}: {count} "
                f"(ghcr.io: {ghcr_count}, Docker Hub: {dockerhub_count})"
            )
            total_count += count
            docker_stats[stat_key] = keep_one_stat_by_day(
                [*docker_stats.get(stat_key, []), [now_str, count]]
            )

    total_count_human = number_human_format(total_count)
    logging.info(f"Total docker pulls: {total_count_human} ({total_count})")

    # Update the badge in the README files, and DOCKER_PULLS_BADGE in build.py,
    # that gives the docker pulls number of the home page (docs/index.md)
    badge_pattern = re.compile(r"(?<=pulls-)[^-]+(?=-blue)")
    for readme in [
        f"{REPO_HOME}/README.md",
        f"{REPO_HOME}/mega-linter-runner/README.md",
        f"{REPO_HOME}/.automation/build.py",
    ]:
        text = open(readme, encoding="utf-8").read()
        updated = badge_pattern.sub(total_count_human, text)
        if updated != text:
            open(readme, "w", encoding="utf-8").write(updated)

    with open(DOCKER_STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(docker_stats, f, indent=4, sort_keys=True)


# ---------------------------------------------------------------------------
# Standalone execution — print a summary table
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    update_docker_pulls_counter()
