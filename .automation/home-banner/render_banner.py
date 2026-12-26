#!/usr/bin/env python3
# Renders docs/assets/images/megalinter-banner.png, the banner of the home page, from banner.html,
# with the figures of the documentation (see README.md).
# Usage: python .automation/home-banner/render_banner.py [--browser <path to Edge or Chrome>]
import argparse
import json
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
REPO_HOME = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "home-animation"))
from render import find_browser  # noqa: E402

OUTPUT_PNG = REPO_HOME / "docs" / "assets" / "images" / "megalinter-banner.png"
WIDTH = 2200
HEIGHT = 528


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Path to Microsoft Edge or Google Chrome")
    arguments = parser.parse_args()
    browser = find_browser(arguments.browser)
    figures = read_figures()
    logging.info(f"Figures: {figures}")
    url = (HERE / "banner.html").as_uri() + "?" + urlencode(figures)
    with tempfile.TemporaryDirectory() as work_dir:
        subprocess.run(
            [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                f"--user-data-dir={Path(work_dir) / 'profile'}",
                f"--window-size={WIDTH},{HEIGHT}",
                "--timeout=15000",
                f"--screenshot={OUTPUT_PNG}",
                url,
            ],
            capture_output=True,
            check=True,
        )
    logging.info(f"Written {OUTPUT_PNG.relative_to(REPO_HOME)}")


# The figures shown on the banner, from the files that build.py keeps up to date
def read_figures():
    home = (REPO_HOME / "docs" / "index.md").read_text(encoding="utf-8")
    build = (REPO_HOME / ".automation" / "build.py").read_text(encoding="utf-8")
    used_by = (REPO_HOME / "docs" / "used-by-stats.md").read_text(encoding="utf-8")
    runner = json.loads(
        (REPO_HOME / "mega-linter-runner" / "package.json").read_text(encoding="utf-8")
    )
    linters = re.search(r"\*\*(\d+) linters\*\*", home).group(1)
    # DOCKER_PULLS_BADGE of build.py, updated by docker_stats.py
    pulls = float(re.search(r"docker%20pulls-([\d.]+)M", build).group(1))
    repos = int(re.search(r"label=Used%20by&message=(\d+)", used_by).group(1))
    return {
        "major": runner["version"].split(".")[0],
        "linters": linters,
        # Rounded down: the banner says "29M downloads" for 29.8M pulls, "6,400+ repos" for 6454
        "pulls": int(pulls),
        "repos": repos // 100 * 100,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
