#!/usr/bin/env python3
# Renders docs/assets/images/megalinter-tour.gif, the animation of the home page, from scene.html and
# the captures of real runs on https://github.com/oxsecurity/megalinter-demo (see README.md).
# Usage: python .automation/home-animation/render.py [--browser <path to Edge or Chrome>]
# cspell:ignore MEDIANCUT tobytes FLOYDSTEINBERG
import argparse
import concurrent.futures
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown
from PIL import Image

HERE = Path(__file__).resolve().parent
REPO_HOME = HERE.parent.parent
OUTPUT_GIF = REPO_HOME / "docs" / "assets" / "images" / "megalinter-tour.gif"
SCENE_DATA_JS = HERE / "scene-data.js"
WIDTH = 1280
HEIGHT = 720
MAX_GIF_BYTES = 2 * 1024 * 1024
PALETTE_COLORS = 256
PARALLEL_BROWSERS = 4
DEFAULT_BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "microsoft-edge",
    "google-chrome",
    "chromium",
]
ANSI_SGR_REGEX = re.compile(r"\x1b\[([0-9;]*)m")
ANSI_CLASSES = {
    "1": "b",
    "31": "red",
    "91": "red",
    "32": "green",
    "92": "green",
    "33": "yellow",
    "93": "yellow",
    "36": "cyan",
    "96": "cyan",
    "94": "blue",
}


# Console output with ANSI colors -> HTML lines
def ansi_to_html_lines(text):
    lines = []
    for line in text.splitlines():
        classes = []
        parts = []
        position = 0
        for match in ANSI_SGR_REGEX.finditer(line):
            text_end = match.start()
            parts.append(span(line[position:text_end], classes))
            for code in match.group(1).split(";"):
                if code in ("", "0"):
                    classes = []
                elif code in ANSI_CLASSES:
                    classes = classes + [ANSI_CLASSES[code]]
            position = match.end()
        parts.append(span(line[position:], classes))
        lines.append("".join(parts))
    return lines


def span(text, classes):
    if text == "":
        return ""
    if not classes:
        return html.escape(text)
    return f'<span class="{" ".join(classes)}">{html.escape(text)}</span>'


def diff_to_html_lines(diff):
    lines = []
    for line in diff.splitlines():
        if line.startswith(("diff --git", "index ", "--- ", "+++ ")):
            continue
        css = {"+": "add", "-": "del", "@": "hunk"}.get(line[:1], "")
        lines.append(f'<span class="{css}">{html.escape(line)}</span>')
    return lines


# Part of a git diff about one file
def file_diff(diff, path):
    part = diff.split(f"diff --git a/{path} b/{path}\n", 1)[1]
    return part.split("\ndiff --git ", 1)[0]


def read_capture(name):
    return (HERE / "captures" / name).read_text(encoding="utf-8")


# The scene reads its texts from scene-data.js: a page opened from file:// can not fetch files
def write_scene_data():
    agent = read_capture("agent-fix.md")
    data = {
        "nativeRun": ansi_to_html_lines(read_capture("native-run.txt")),
        "nativeRerun": ansi_to_html_lines(read_capture("native-rerun.txt")),
        "prComment": markdown.markdown(
            read_capture("pr-comment.md"), extensions=["tables"]
        ),
        "agentPrompt": agent.split("## Prompt", 1)[1].split("##", 1)[0].strip(),
        "agentSteps": [
            line[2:]
            for line in agent.split("## Steps", 1)[1].splitlines()
            if line.startswith("- ")
        ],
        "agentDiff": diff_to_html_lines(
            file_diff(read_capture("agent-fix.diff"), "app/alerts.py")
        ),
    }
    SCENE_DATA_JS.write_text(
        "window.SCENE_DATA = " + json.dumps(data, indent=1) + ";\n", encoding="utf-8"
    )


def find_browser(browser):
    for candidate in [browser] if browser else DEFAULT_BROWSERS:
        path = shutil.which(candidate) or (
            candidate if os.path.isfile(candidate) else None
        )
        if path:
            return path
    sys.exit("Edge or Chrome not found: pass its path with --browser")


def browser_command(browser, profile_dir, *args):
    # A fresh profile per call: a profile still used by another headless browser makes it write nothing
    return [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--hide-scrollbars",
        "--force-device-scale-factor=1",
        f"--user-data-dir={profile_dir}",
        f"--window-size={WIDTH},{HEIGHT}",
        "--timeout=15000",
        *args,
    ]


# Durations of the frames, computed by the scene itself
def list_frames(browser, work_dir):
    url = (HERE / "scene.html").as_uri() + "?list"
    output = subprocess.run(
        browser_command(browser, work_dir / "profile-list", "--dump-dom", url),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    frames_json = re.search(r'<pre id="frames"[^>]*>(.*?)</pre>', output, re.DOTALL)
    return json.loads(html.unescape(frames_json.group(1)))


def screenshot(browser, work_dir, index):
    png = work_dir / f"frame-{index:04d}.png"
    url = (HERE / "scene.html").as_uri() + f"?frame={index}"
    subprocess.run(
        browser_command(
            browser, work_dir / f"profile-{index}", f"--screenshot={png}", url
        ),
        capture_output=True,
        check=True,
    )
    return png


# One palette for every frame, so that the colors do not change between frames
def build_palette(images):
    sample = Image.new("RGB", (WIDTH, HEIGHT * len(images)))
    for position, image in enumerate(images):
        sample.paste(image, (0, HEIGHT * position))
    return sample.quantize(colors=PALETTE_COLORS, method=Image.Quantize.MEDIANCUT)


def encode_gif(pngs, durations):
    images = [Image.open(png).convert("RGB") for png in pngs]
    frames = []
    frame_durations = []
    for image, duration in zip(images, durations):
        if frames and image.tobytes() == frames[-1].tobytes():
            frame_durations[-1] += duration
            continue
        frames.append(image)
        frame_durations.append(duration)
    palette = build_palette(frames)
    quantized = [
        frame.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG)
        for frame in frames
    ]
    quantized[0].save(
        OUTPUT_GIF,
        save_all=True,
        append_images=quantized[1:],
        duration=frame_durations,
        loop=0,
        optimize=True,
    )
    return len(quantized), sum(frame_durations)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", help="Path of Microsoft Edge or Google Chrome")
    browser = find_browser(parser.parse_args().browser)
    write_scene_data()
    with tempfile.TemporaryDirectory() as work:
        work_dir = Path(work)
        durations = list_frames(browser, work_dir)
        logging.info(f"Rendering {len(durations)} frames with {browser}")
        with concurrent.futures.ThreadPoolExecutor(PARALLEL_BROWSERS) as executor:
            pngs = list(
                executor.map(
                    lambda index: screenshot(browser, work_dir, index),
                    range(len(durations)),
                )
            )
        count, total = encode_gif(pngs, durations)
    size = OUTPUT_GIF.stat().st_size
    logging.info(
        f"Wrote {OUTPUT_GIF}: {count} frames, {total / 1000:.1f}s, {size / 1024 / 1024:.2f} MB"
    )
    if size > MAX_GIF_BYTES:
        sys.exit(f"The animation is larger than {MAX_GIF_BYTES / 1024 / 1024:.0f} MB")


if __name__ == "__main__":
    main()
