#!/usr/bin/env python
"""Entries of the page "They talk about MegaLinter" (docs/articles.md).

The entries are in articles.json, next to this script:

- render: writes the cards in docs/articles.md (--check: only fails when the page is not up to date)
- check: opens the page of every entry (--update: writes the date in the entries that are fine)
- inspect <url>...: shows the title, authors, date and mentions of MegaLinter of a page
"""

from __future__ import annotations

import argparse
import html
import io
import json
import logging
import os
import re
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(SKILL_DIR, "articles.json")
REPO_HOME = os.path.dirname(os.path.dirname(os.path.dirname(SKILL_DIR)))
PAGE_FILE = os.path.join(REPO_HOME, "docs", "articles.md")
START_MARKER = "<!-- articles-start -->"
END_MARKER = "<!-- articles-end -->"

# Order of the sections of the page. A new language is added here
LANGUAGES = {
    "en": "English",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "pt": "Portuguese",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
}
REQUIRED_KEYS = {"type", "title", "url", "source", "language", "authors", "date"}
TYPES = ("article", "video", "website")
DATE_REGEX = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")
# First release of MegaLinter: an older date is the one of a page updated since
FIRST_RELEASE_MONTH = "2020-10"
TRACKING_REGEX = re.compile(r"utm_.*|gclid|fbclid|gi|si|feature|source|trk|ref")
EXCERPTS_NUMBER = 5

USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36",
    "curl/8.10.1",
)
TIMEOUT_SECONDS = 30
RETRY_WAIT_SECONDS = 5
# Connection problem, answer cut before its end, unknown charset
FETCH_ERRORS = (OSError, HTTPException, LookupError, ValueError)
MENTION_REGEX = re.compile(r"mega-?\s?linter", re.IGNORECASE)
YOUTUBE_HOSTS = ("www.youtube.com", "youtube.com", "youtu.be")


def read_entries() -> list[dict]:
    with open(DATA_FILE, encoding="utf-8") as file:
        return json.load(file)


def write_entries(entries: list[dict]) -> None:
    with open(DATA_FILE, "w", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")


def remove_tracking(url: str) -> str:
    parts = urlsplit(url)
    # The other parameters stay as written: encoding them again would change the link
    query = [
        parameter
        for parameter in parts.query.split("&")
        if not TRACKING_REGEX.fullmatch(parameter.partition("=")[0])
    ]
    return parts._replace(query="&".join(query)).geturl()


def is_valid_date(value: str) -> bool:
    if not value:
        return True
    if not DATE_REGEX.fullmatch(value):
        return False
    try:
        format_date(value)
    except ValueError:
        return False
    return True


def find_problems(entries: list[dict]) -> list[str]:
    problems = []
    urls = set()
    for entry in entries:
        name = entry.get("url") or entry.get("title")
        missing = REQUIRED_KEYS - entry.keys()
        if missing:
            problems.append(f"{name}: missing {', '.join(sorted(missing))}")
            continue
        if entry["type"] not in TYPES:
            problems.append(f"{name}: unknown type {entry['type']}")
        if entry["language"] not in LANGUAGES:
            problems.append(f"{name}: unknown language {entry['language']}")
        if not is_valid_date(entry["date"]):
            problems.append(f"{name}: not a valid YYYY, YYYY-MM or YYYY-MM-DD date")
        elif (
            entry["date"] and entry["date"] < FIRST_RELEASE_MONTH[: len(entry["date"])]
        ):
            problems.append(f"{name}: date before the first release of MegaLinter")
        links = [entry["url"], *[a["url"] for a in entry["authors"] if a.get("url")]]
        for link in links:
            if not re.fullmatch(r"https?://[^\s()<>]+", link):
                problems.append(f"{name}: not a valid link: {link}")
        if remove_tracking(entry["url"]) != entry["url"]:
            problems.append(f"{name}: tracking parameters in the link")
        if entry["url"] in urls:
            problems.append(f"{name}: listed twice")
        urls.add(entry["url"])
    return problems


def escape_markdown(text: str) -> str:
    # Python-Markdown has no backslash escape for "<"
    return re.sub(r"([\\`*_\[\]>])", r"\\\1", text).replace("<", "&lt;")


def format_date(value: str) -> str:
    if not value:
        return ""
    parts = [int(part) for part in value.split("-")]
    day = date(*parts, *[1] * (3 - len(parts)))
    if len(parts) == 1:
        return f"{day:%Y}"
    return f"{day:%b %Y}" if len(parts) == 2 else f"{day.day} {day:%b %Y}"


def render_link(text: str, url: str, css_class: str = "") -> str:
    css_class = f".{css_class} " if css_class else ""
    return f"[{escape_markdown(text)}]({url}){{{css_class}target=_blank}}"


def render_card(entry: dict) -> str:
    kind = f"{entry['type'].capitalize()} · {LANGUAGES[entry['language']]}"
    authors = " and ".join(
        (
            render_link(author["name"], author["url"])
            if author.get("url")
            else escape_markdown(author["name"])
        )
        for author in entry["authors"]
    )
    details = " · ".join(filter(None, [authors, format_date(entry["date"])]))
    blocks = [
        f'<div class="ml-article ml-article-{entry["type"]}" markdown>',
        f'<p class="ml-article-cover"><span>{kind}</span>'
        f"<strong>{html.escape(entry['source'])}</strong></p>",
        render_link(entry["title"], entry["url"], "ml-article-title"),
        details,
        "</div>",
    ]
    return "\n\n".join(filter(None, blocks))


def render_cards(entries: list[dict]) -> str:
    # Most recent first, entries without date at the end
    entries = sorted(entries, key=lambda entry: entry["date"], reverse=True)
    cards = "\n\n".join(render_card(entry) for entry in entries)
    return f'<div class="ml-articles" markdown>\n\n{cards}\n\n</div>'


def render_entries(entries: list[dict]) -> str:
    blocks = []
    for language, label in LANGUAGES.items():
        articles = [
            entry
            for entry in entries
            if entry["type"] == "article" and entry["language"] == language
        ]
        if articles:
            blocks += [f"## {label} articles", render_cards(articles)]
    videos = [entry for entry in entries if entry["type"] == "video"]
    if videos:
        blocks += ["## Videos", render_cards(videos)]
    websites = [entry for entry in entries if entry["type"] == "website"]
    if websites:
        websites = sorted(websites, key=lambda entry: entry["title"].lower())
        links = [f"- {render_link(site['title'], site['url'])}" for site in websites]
        blocks += [
            "## Web Sites",
            "Lists of tools where you can find MegaLinter.",
            '<div class="ml-article-links" markdown>\n\n'
            + "\n".join(links)
            + "\n\n</div>",
        ]
    return "\n\n".join(blocks)


def build_page(page: str, entries: list[dict]) -> str:
    before, separator, rest = page.partition(START_MARKER)
    _old, end_separator, after = rest.partition(END_MARKER)
    if not separator or not end_separator:
        raise ValueError(f"{START_MARKER} or {END_MARKER} not found in {PAGE_FILE}")
    return f"{before}{START_MARKER}\n\n{render_entries(entries)}\n\n{END_MARKER}{after}"


def render(check_only: bool) -> int:
    entries = read_entries()
    problems = find_problems(entries)
    for problem in problems:
        logging.error(problem)
    if problems:
        return 1
    with open(PAGE_FILE, encoding="utf-8") as file:
        page = file.read()
    new_page = build_page(page, entries)
    if not check_only:
        with open(PAGE_FILE, "w", encoding="utf-8", newline="\n") as file:
            file.write(new_page)
        logging.info(f"{len(entries)} entries written in {PAGE_FILE}")
    elif page != new_page:
        logging.error(
            "docs/articles.md is not up to date: "
            "run python .claude/skills/update-articles/articles.py render and commit it"
        )
        return 1
    return 0


def fetch(url: str, user_agent: str) -> tuple[str, str]:
    request = Request(
        quote(url, safe="/:?&=#%+,;@~!$'*[]()"),
        headers={"User-Agent": user_agent, "Accept-Language": "en"},
    )
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # nosec B310
        charset = response.headers.get_content_charset() or "utf-8"
        content = response.read().decode(charset, "replace")
        return remove_tracking(response.url), content


def read_text(content: str) -> str:
    # Without the scripts and the attributes: an error page also contains its own URL
    return re.sub(
        r"<(script|style)\b.*?</\1>|<[^>]+>",
        " ",
        content,
        flags=re.DOTALL | re.IGNORECASE,
    )


def check_video(entry: dict) -> tuple[str, str]:
    # The page of a deleted video answers 200: only the oEmbed API tells that it is gone
    query = urlencode({"url": entry["url"], "format": "json"})
    try:
        _url, content = fetch(f"https://www.youtube.com/oembed?{query}", USER_AGENTS[0])
        video = json.loads(content)
        return "ok", f"{video['title']} by {video['author_name']}"
    except HTTPError as error:
        if error.code in (400, 404):
            return "gone", f"YouTube does not know this video (HTTP {error.code})"
        return "not verified", f"HTTP {error.code}, maybe a private video"
    except FETCH_ERRORS as error:
        return "not verified", str(error) or type(error).__name__


def check_page(entry: dict) -> tuple[str, str]:
    errors = []
    for user_agent in USER_AGENTS:
        try:
            final_url, content = fetch(entry["url"], user_agent)
        except HTTPError as error:
            errors.append(f"HTTP {error.code}")
        except URLError as error:
            # EAI_AGAIN: the DNS server did not answer, the domain can still exist
            unknown_host = (
                isinstance(error.reason, socket.gaierror)
                and error.reason.errno != socket.EAI_AGAIN
            )
            errors.append("unknown domain" if unknown_host else str(error.reason))
        except FETCH_ERRORS as error:
            errors.append(str(error) or type(error).__name__)
        else:
            if not MENTION_REGEX.search(read_text(content)):
                return "no mention", f"opened {final_url}"
            if final_url.split("#")[0] != entry["url"].split("#")[0]:
                return "moved", final_url
            return "ok", ""
    gone = all(error in ("HTTP 404", "HTTP 410", "unknown domain") for error in errors)
    return "gone" if gone else "not verified", ", ".join(errors)


def check_entry(entry: dict) -> tuple[str, str]:
    if urlsplit(entry["url"]).hostname in YOUTUBE_HOSTS:
        return check_video(entry)
    return check_page(entry)


def check(update: bool) -> int:
    entries = read_entries()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check_entry, entries))
    # Medium refuses parallel requests: these pages are opened again, one at a time
    for index, entry in enumerate(entries):
        if results[index][0] == "not verified":
            time.sleep(RETRY_WAIT_SECONDS)
            results[index] = check_entry(entry)
    counts: dict[str, int] = {}
    for entry, (status, detail) in zip(entries, results, strict=True):
        counts[status] = counts.get(status, 0) + 1
        logging.info(f"{status:<13}{entry['url']}{f' -> {detail}' if detail else ''}")
        if status == "ok":
            entry["checked"] = date.today().isoformat()
    logging.info(", ".join(f"{count} {status}" for status, count in counts.items()))
    if update:
        write_entries(entries)
    return 0


def find_first(patterns: tuple[str, ...], content: str) -> str:
    for pattern in patterns:
        match = re.search(pattern, content, re.IGNORECASE | re.DOTALL)
        if match:
            return " ".join(html.unescape(match[1]).split())
    return ""


def read_heading(content: str) -> str:
    match = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.IGNORECASE | re.DOTALL)
    # The tags are removed first: once decoded, "&lt;String&gt;" looks like one
    return " ".join(html.unescape(read_text(match[1])).split()) if match else ""


def describe_page(url: str) -> dict:
    try:
        final_url, content = fetch(url, USER_AGENTS[0])
    except FETCH_ERRORS as error:
        return {"url": url, "error": str(error) or type(error).__name__}

    def meta(name: str) -> tuple[str, str]:
        attribute = rf'(?:name|property|itemprop)="{name}"'
        return (
            rf'<meta[^>]*{attribute}[^>]*content="([^"]*)"',
            rf'<meta[^>]*content="([^"]*)"[^>]*{attribute}',
        )

    text = " ".join(html.unescape(read_text(content)).split())
    mentions = list(MENTION_REGEX.finditer(text))
    return {
        "url": final_url,
        "title": find_first((*meta("og:title"), r"<title[^>]*>(.*?)</title>"), content),
        # Often better than the title, written for the search engines
        "heading": read_heading(content),
        "author": find_first(
            (
                *meta("author"),
                r'"author"\s*:\s*[\[{][^}]*?"name"\s*:\s*"([^"]+)"',
                r'"ownerChannelName"\s*:\s*"([^"]+)"',
            ),
            content,
        ),
        "date": find_first(
            (
                # Before published_time: on Medium, this one is the date of the last change
                r'"datePublished"\s*:\s*"([^"]+)"',
                *meta("datePublished"),
                *meta("article:published_time"),
                r'<time[^>]*datetime="([^"]+)"',
            ),
            content,
        ),
        "words": len(text.split()),
        "mentions": len(mentions),
        "excerpts": [
            # Flake8 and Black do not agree on the spaces of this slice
            text[max(0, mention.start() - 100) : mention.end() + 100]  # noqa: E203
            for mention in mentions[:: len(mentions) // EXCERPTS_NUMBER + 1]
        ],
    }


def inspect(urls: list[str]) -> int:
    with ThreadPoolExecutor(max_workers=8) as pool:
        pages = list(pool.map(describe_page, urls))
    logging.info(json.dumps(pages, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("render").add_argument("--check", action="store_true")
    commands.add_parser("check").add_argument("--update", action="store_true")
    commands.add_parser("inspect").add_argument("urls", nargs="+")
    arguments = parser.parse_args()
    if arguments.command == "render":
        return render(arguments.check)
    if arguments.command == "check":
        return check(arguments.update)
    return inspect(arguments.urls)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
