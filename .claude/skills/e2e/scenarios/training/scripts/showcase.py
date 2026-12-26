#!/usr/bin/env python3
# Builds one HTML page for a batch of training e2e runs, to publish as a claude.ai artifact
#
#   python showcase.py run.json [more.json ...] > index.html
#
# run.json: {"id", "date", "agent", "levels", "course_commit", "megalinter_commit", "wall_clock",
#            "labs": [{"lab", "title", "agent", "fidelity", "status", "findings": [str],
#                      "captures": [{"file": "path.png", "caption": str}]}]}
# Captures are inlined as data URIs (keep each under ~300 KB, and fewer than 150 per page).
import base64
import html
import json
import mimetypes
import os
import sys

STATUS_CLASS = {
    "OK": "ok",
    "FIXED": "fixed",
    "OPEN": "open",
    "SKIP": "skip",
    "NOT COVERED": "skip",
}


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def levels_label(levels) -> str:
    if isinstance(levels, list):
        levels = ", ".join(str(level) for level in levels)
    return f"Level {levels}" if "," not in str(levels) else f"Levels {levels}"


def data_uri(path: str) -> str:
    mime = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as image_file:
        return (
            f"data:{mime};base64,{base64.b64encode(image_file.read()).decode('ascii')}"
        )


def render_lab(lab: dict, base_dir: str) -> str:
    status = lab.get("status", "NOT COVERED")
    findings = "".join(f"<li>{esc(f)}</li>" for f in lab.get("findings", []))
    captures = ""
    for capture in lab.get("captures", []):
        path = os.path.join(base_dir, capture["file"])
        if os.path.isfile(path):
            captures += (
                f'<figure><img src="{data_uri(path)}" alt="{esc(capture.get("caption", ""))}">'
                f'<figcaption>{esc(capture.get("caption", ""))}</figcaption></figure>'
            )
    return (
        f'<section class="lab" id="lab-{esc(lab["lab"]).replace(".", "-")}">'
        f'<h3>Lab {esc(lab["lab"])}: {esc(lab.get("title", ""))} '
        f'<span class="st {STATUS_CLASS.get(status, "skip")}">{esc(status)}</span></h3>'
        f'<p class="meta">{esc(lab.get("agent", "-"))} · {esc(lab.get("fidelity", "F1"))}</p>'
        f'{"<ul>" + findings + "</ul>" if findings else ""}'
        f'<div class="caps">{captures}</div></section>'
    )


def render_run(run: dict, base_dir: str) -> str:
    counts: dict[str, int] = {}
    for lab in run.get("labs", []):
        counts[lab.get("status", "NOT COVERED")] = (
            counts.get(lab.get("status", "NOT COVERED"), 0) + 1
        )
    summary = " · ".join(
        f"{count} {esc(status)}" for status, count in sorted(counts.items())
    )
    labs = "".join(render_lab(lab, base_dir) for lab in run.get("labs", []))
    return (
        f'<article><h2>{esc(run.get("date", ""))}'
        f' · {esc(levels_label(run.get("levels", "")))}'
        f' · {esc(run.get("agent", ""))}</h2>'
        f'<p class="meta">course {esc(run.get("course_commit", ""))}'
        f' · megalinter {esc(run.get("megalinter_commit", ""))}'
        f' · wall clock {esc(run.get("wall_clock", ""))}</p><p>{summary}</p>{labs}</article>'
    )


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Training e2e runs</title>
<style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#0f1217);--ink:light-dark(#10131a,#e8eaee);
--mute:light-dark(#5a6070,#9aa1ad);--rule:light-dark(#dde0e6,#2a2f38)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,sans-serif;
padding:24px max(5vw,16px);max-width:1100px;margin-inline:auto}
h1{font-size:clamp(28px,4vw,40px);line-height:1.1}
h2{margin-top:40px;border-top:3px solid var(--ink);padding-top:12px}h3{font-size:18px;margin:0}
.meta{color:var(--mute);font-size:14px;margin:2px 0 6px}
.lab{border-bottom:1px solid var(--rule);padding:14px 0}
.st{font-size:12px;font-weight:600;padding:2px 8px;border-radius:4px;border:1px solid var(--rule);
vertical-align:middle;white-space:nowrap}
.st.ok{border-color:#0b6b3a;color:#0b6b3a}.st.fixed{border-color:#0b4f8a;color:#0b4f8a}
.st.open{border-color:#c1121f;color:#c1121f}.st.skip{color:var(--mute)}
.caps{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:12px;margin-top:8px}
figure{margin:0}img{max-width:100%;height:auto;border:1px solid var(--rule);border-radius:6px}
figcaption{font-size:13px;color:var(--mute)}
</style></head><body><h1>MegaLinter training, end to end runs</h1>{{BODY}}</body></html>
"""


def main() -> None:
    articles = ""
    for run_path in sys.argv[1:]:
        with open(run_path, encoding="utf-8") as run_file:
            run = json.load(run_file)
        articles += render_run(run, os.path.dirname(os.path.abspath(run_path)))
    sys.stdout.buffer.write(PAGE.replace("{{BODY}}", articles).encode("utf-8"))


if __name__ == "__main__":
    main()
