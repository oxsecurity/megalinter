#!/usr/bin/env python3
# Renders the banners shown at the bottom of the pull request comments (see README.md).
# Usage: python .automation/comment-banners/render_banners.py [--browser <path to Edge or Chrome>]
import argparse
import logging
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_HOME = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "home-animation"))
from render import find_browser  # noqa: E402

IMAGES_DIR = REPO_HOME / "docs" / "assets" / "images"
BANNERS = {
    "ox-banner-light.html": "ox-banner-light.png",
    "ox-banner.html": "ox-banner.png",
}
WIDTH = 1660
HEIGHT = 180


def main():
    parser = argparse.ArgumentParser(description="Renders the comment banners")
    parser.add_argument("--browser", help="Path to Microsoft Edge or Google Chrome")
    arguments = parser.parse_args()
    browser = find_browser(arguments.browser)
    with tempfile.TemporaryDirectory() as work_dir:
        for source, image in BANNERS.items():
            output = IMAGES_DIR / image
            screenshot = Path(work_dir) / image
            subprocess.run(
                [
                    browser,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-first-run",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=1",
                    # Transparent around the rounded corners
                    "--default-background-color=00000000",
                    f"--user-data-dir={Path(work_dir) / Path(source).stem}",
                    f"--window-size={WIDTH},{HEIGHT}",
                    "--timeout=15000",
                    f"--screenshot={screenshot}",
                    (HERE / source).as_uri(),
                ],
                capture_output=True,
                check=True,
            )
            # The browser can exit 0 and write nothing: the move then fails
            shutil.move(screenshot, output)
            logging.info(f"Written {output.relative_to(REPO_HOME)}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
