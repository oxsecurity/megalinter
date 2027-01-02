#!/usr/bin/env python
"""Entries of the page "They talk about MegaLinter" (docs/articles.md).

The entries are in articles.json, next to this script:

- render: writes the cards in docs/articles.md (--check: only fails when the page is not up to date)
- check: opens the page of every entry (--update: writes the date in the entries that are fine)
- inspect <url>...: shows the title, authors, date and mentions of MegaLinter of a page
- pictures: downloads the missing logos and author pictures (--refresh: again, --remove: for ever).
  The only command that needs Pillow
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import logging
import os
import re
import socket
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(SKILL_DIR, "articles.json")
REPO_HOME = os.path.dirname(os.path.dirname(os.path.dirname(SKILL_DIR)))
PAGE_FILE = os.path.join(REPO_HOME, "docs", "articles.md")
PICTURES_FILE = os.path.join(SKILL_DIR, "pictures.json")
PICTURES_URL = "assets/images/articles"
PICTURES_DIR = os.path.join(REPO_HOME, "docs", *PICTURES_URL.split("/"))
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

PICTURE_SIZE = 96
MIN_PICTURE_SIZE = 32
MAX_PICTURE_BYTES = 5_000_000
MAX_PICTURE_PIXELS = 20_000_000
# No SVG: it can contain scripts
PICTURE_FORMATS = ("PNG", "JPEG", "GIF", "WEBP", "ICO")
LINKEDIN_REGEX = re.compile(r"(.*\.)?(linkedin|licdn)\.com")
# Medium: picture of the accounts that did not choose one
DEFAULT_PICTURE_REGEX = re.compile(r"1\*dmbNkD5D-u45r44go_cf0g")
# The pages link small pictures. Gravatar: an error rather than its default picture
PICTURE_URL_CHANGES = (
    (re.compile(r"resize:fill:\d+:\d+"), "resize:fill:192:192"),
    (re.compile(r"/width=\d+,height=\d+,"), "/width=192,height=192,"),
    (re.compile(r"(gravatar\.com/.*[?&]d=)[^&]*"), r"\g<1>404"),
)


def read_entries() -> list[dict]:
    with open(DATA_FILE, encoding="utf-8") as file:
        return json.load(file)


def write_entries(entries: list[dict]) -> None:
    with open(DATA_FILE, "w", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")


def read_pictures() -> dict[str, dict]:
    with open(PICTURES_FILE, encoding="utf-8") as file:
        return json.load(file)


def write_pictures(pictures: dict[str, dict]) -> None:
    with open(PICTURES_FILE, "w", encoding="utf-8", newline="\n") as file:
        content = json.dumps(pictures, indent=2, ensure_ascii=False, sort_keys=True)
        file.write(content + "\n")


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


def list_picture_names(entries: list[dict]) -> dict[str, dict[str, list[dict]]]:
    names: dict[str, dict[str, list[dict]]] = {"authors": {}, "logos": {}}
    for entry in entries:
        names["logos"].setdefault(entry["source"], []).append(entry)
        # With several authors, a card has no picture
        if len(entry["authors"]) == 1:
            name = entry["authors"][0]["name"]
            names["authors"].setdefault(name, []).append(entry)
    return names


def get_picture_file_name(content: bytes) -> str:
    return f"{hashlib.sha256(content).hexdigest()[:16]}.webp"


def list_picture_files() -> list[str]:
    return sorted(os.listdir(PICTURES_DIR)) if os.path.isdir(PICTURES_DIR) else []


def list_used_pictures(pictures: dict[str, dict]) -> set[str]:
    return {
        record["file"]
        for records in pictures.values()
        for record in records.values()
        if "removed" not in record
    }


def find_picture_problems(entries: list[dict], pictures: dict[str, dict]) -> list[str]:
    names = list_picture_names(entries)
    problems = [
        f"Picture of {name}: no entry uses it"
        for kind, records in pictures.items()
        for name, record in records.items()
        if "removed" not in record and name not in names[kind]
    ]
    used = list_used_pictures(pictures)
    files = list_picture_files()
    problems += [f"{file}: missing picture" for file in sorted(used.difference(files))]
    for file in files:
        if file not in used:
            problems.append(f"{file}: unused picture")
            continue
        with open(os.path.join(PICTURES_DIR, file), "rb") as picture:
            if get_picture_file_name(picture.read()) != file:
                problems.append(f"{file}: not written by the pictures command")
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


def render_picture(pictures: dict[str, dict], kind: str, name: str, size: int) -> str:
    file = pictures[kind].get(name, {}).get("file")
    if not file:
        return ""
    # Decorative: the name is next to it. off-glb: no lightbox
    return (
        f'<img src="{PICTURES_URL}/{file}" alt="" width="{size}" height="{size}" '
        'loading="lazy" class="off-glb">'
    )


def get_initials(name: str) -> str:
    return "".join(word[0] for word in name.split()[:2]).upper()


def render_author(author: dict) -> str:
    name = html.escape(author["name"])
    if not author.get("url"):
        return name
    return f'<a href="{html.escape(author["url"])}" target="_blank">{name}</a>'


def render_details(entry: dict, pictures: dict[str, dict]) -> str:
    authors = entry["authors"]
    lines = [
        " and ".join(render_author(author) for author in authors),
        format_date(entry["date"]),
    ]
    # The spaces between the blocks are not displayed: without them, the search of the
    # site indexes "ALAnn Lee3 May" as the words of a card
    text = " ".join(f"<span>{line}</span>" for line in lines if line)
    if not text:
        return ""
    face = ""
    if len(authors) == 1:
        name = authors[0]["name"]
        face = render_picture(pictures, "authors", name, 40) or (
            f'<span aria-hidden="true">{html.escape(get_initials(name))}</span>'
        )
        face = f'<span class="ml-article-face">{face}</span> '
    return f'<p class="ml-article-details">{face}<span>{text}</span></p>'


def render_card(entry: dict, pictures: dict[str, dict]) -> str:
    kind = f"{entry['type'].capitalize()} · {LANGUAGES[entry['language']]}"
    source = entry["source"]
    # A long domain can go to the next line after a dot
    name = html.escape(source).replace(".", ".<wbr>")
    logo = render_picture(pictures, "logos", source, 40) or (
        f'<span aria-hidden="true">{html.escape(source[0].upper())}</span>'
    )
    blocks = [
        f'<div class="ml-article ml-article-{entry["type"]}" markdown>',
        f'<p class="ml-article-cover"><span class="ml-article-logo">{logo}</span> '
        f"<span><small>{kind}</small> <strong>{name}</strong></span></p>",
        render_link(entry["title"], entry["url"], "ml-article-title"),
        render_details(entry, pictures),
        "</div>",
    ]
    return "\n\n".join(filter(None, blocks))


def render_cards(entries: list[dict], pictures: dict[str, dict]) -> str:
    # Most recent first, entries without date at the end
    entries = sorted(entries, key=lambda entry: entry["date"], reverse=True)
    cards = "\n\n".join(render_card(entry, pictures) for entry in entries)
    return f'<div class="ml-articles" markdown>\n\n{cards}\n\n</div>'


def render_website(entry: dict, pictures: dict[str, dict]) -> str:
    logo = render_picture(pictures, "logos", entry["source"], 20)
    return f"- {logo}{render_link(entry['title'], entry['url'])}"


def render_entries(entries: list[dict], pictures: dict[str, dict]) -> str:
    blocks = []
    for language, label in LANGUAGES.items():
        articles = [
            entry
            for entry in entries
            if entry["type"] == "article" and entry["language"] == language
        ]
        if articles:
            blocks += [f"## {label} articles", render_cards(articles, pictures)]
    videos = [entry for entry in entries if entry["type"] == "video"]
    if videos:
        blocks += ["## Videos", render_cards(videos, pictures)]
    websites = [entry for entry in entries if entry["type"] == "website"]
    if websites:
        websites = sorted(websites, key=lambda entry: entry["title"].lower())
        links = [render_website(entry, pictures) for entry in websites]
        blocks += [
            "## Web Sites",
            "Lists of tools where you can find MegaLinter.",
            '<div class="ml-article-links" markdown>\n\n'
            + "\n".join(links)
            + "\n\n</div>",
        ]
    return "\n\n".join(blocks)


def build_page(page: str, entries: list[dict], pictures: dict[str, dict]) -> str:
    before, separator, rest = page.partition(START_MARKER)
    _old, end_separator, after = rest.partition(END_MARKER)
    if not separator or not end_separator:
        raise ValueError(f"{START_MARKER} or {END_MARKER} not found in {PAGE_FILE}")
    cards = render_entries(entries, pictures)
    return f"{before}{START_MARKER}\n\n{cards}\n\n{END_MARKER}{after}"


def render(check_only: bool) -> int:
    entries = read_entries()
    pictures = read_pictures()
    picture_problems = find_picture_problems(entries, pictures)
    problems = find_problems(entries) + picture_problems
    for problem in problems:
        logging.error(problem)
    if picture_problems:
        logging.error(
            "Update the pictures with "
            "python .claude/skills/update-articles/articles.py pictures"
        )
    if problems:
        return 1
    with open(PAGE_FILE, encoding="utf-8") as file:
        page = file.read()
    new_page = build_page(page, entries, pictures)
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


class TagReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("link", "img"):
            values = {name: value or "" for name, value in attrs}
            self.tags.append((tag, values))


class HttpsRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_allowed(newurl):
            raise URLError(f"refused redirection to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def is_allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = parts.hostname or ""
    return parts.scheme == "https" and not LINKEDIN_REGEX.fullmatch(host)


def join_url(page_url: str, link: str) -> str:
    try:
        return urljoin(page_url, link.strip())
    except ValueError:
        # Invalid link in the page: refused later by is_allowed
        return ""


def read_tags(content: str) -> list[tuple[str, dict[str, str]]]:
    reader = TagReader()
    try:
        reader.feed(content)
    except AssertionError:
        # Python 3.12 stops at an invalid "<![": the tags read before are kept
        pass
    return reader.tags


def open_page(url: str) -> tuple[str, str]:
    for user_agent in USER_AGENTS if is_allowed(url) else ():
        try:
            return fetch(url, user_agent)
        except FETCH_ERRORS:
            time.sleep(1)
    return url, ""


def list_logos(entry: dict) -> Iterator[str]:
    final_url, content = open_page(entry["url"])
    if urlsplit(entry["url"]).hostname in YOUTUBE_HOSTS:
        # Picture of the channel, the largest at the end
        owner = r'"videoOwnerRenderer":\{"thumbnail":\{"thumbnails":\[(.*?)\]'
        thumbnails = re.search(owner, content)
        urls = re.findall(r'"url":"([^"]+)"', thumbnails[1]) if thumbnails else []
        yield from urls[-1:]
        return
    icons = []
    for tag, values in read_tags(content):
        relations = values.get("rel", "").lower().split()
        if tag == "link" and re.search(r"(?<!mask-)icon", " ".join(relations)):
            default_size = 32 if "icon" in relations else 180
            sizes = [int(size) for size in re.findall(r"\d+", values.get("sizes", ""))]
            size = max(sizes, default=default_size)
            # A large icon is reduced, a small one would be blurry
            order = (size < PICTURE_SIZE, abs(size - 2 * PICTURE_SIZE))
            icons.append((order, join_url(final_url, values.get("href", ""))))
    # Without the page, the site is unknown: favicon.ico can be the one of its host
    if content:
        yield from [icon for _order, icon in sorted(icons)][:3]
        yield urljoin(final_url, "/favicon.ico")


def list_author_pictures(entry: dict) -> Iterator[str]:
    author = entry["authors"][0]
    profile = urlsplit(author.get("url") or "")
    host, path = profile.hostname or "", profile.path.strip("/")
    login = ""
    if host == "github.com" and "/" not in path:
        login = path
    elif host.endswith(".github.io") and not path:
        login = host.removesuffix(".github.io")
    if login:
        yield f"https://github.com/{quote(login)}.png"
    # Only a picture that the page describes with the name of the author
    alt = rf"((picture|photo) of )?{re.escape(author['name'])}"
    for url in (entry["url"], "" if login else author.get("url", "")):
        final_url, content = open_page(url)
        for tag, values in read_tags(content):
            description = " ".join(values.get("alt", "").split())
            if tag == "img" and re.fullmatch(alt, description, re.IGNORECASE):
                yield join_url(final_url, values.get("src", ""))


def encode_picture(content: bytes, is_author: bool) -> bytes | None:
    # Imported on use: the other commands work without Pillow
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(content), formats=PICTURE_FORMATS) as source:
            if source.width * source.height > MAX_PICTURE_PIXELS:
                return None
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    smallest_side = min(image.size)
    if smallest_side < MIN_PICTURE_SIZE:
        return None
    if is_author:
        # GitHub draws a picture of 2 colors for the accounts without one
        if image.getcolors(4):
            return None
        size = min(PICTURE_SIZE, smallest_side)
        image = ImageOps.fit(image, (size, size))
    else:
        image.thumbnail((PICTURE_SIZE, PICTURE_SIZE))
    # Only the pixels are kept: no position, no camera, no color profile
    pixels = Image.new("RGBA", image.size)
    pixels.paste(image)
    output = io.BytesIO()
    pixels.save(output, "WEBP", quality=82)
    return output.getvalue()


def download_picture(url: str, is_author: bool) -> bytes | None:
    for regex, replacement in PICTURE_URL_CHANGES:
        url = regex.sub(replacement, url)
    if not is_allowed(url) or DEFAULT_PICTURE_REGEX.search(url):
        return None
    request = Request(
        quote(url, safe="/:?&=#%+,;@~!$'*[]()"), headers={"User-Agent": USER_AGENTS[0]}
    )
    try:
        opener = build_opener(HttpsRedirectHandler)
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            content = response.read(MAX_PICTURE_BYTES + 1)
    except FETCH_ERRORS:
        return None
    if len(content) > MAX_PICTURE_BYTES:
        return None
    return encode_picture(content, is_author)


def find_picture(kind: str, entries: list[dict]) -> dict | None:
    is_author = kind == "authors"
    for entry in entries:
        for url in list_author_pictures(entry) if is_author else list_logos(entry):
            content = download_picture(url, is_author)
            if content:
                file_name = get_picture_file_name(content)
                os.makedirs(PICTURES_DIR, exist_ok=True)
                with open(os.path.join(PICTURES_DIR, file_name), "wb") as file:
                    file.write(content)
                return {"file": file_name, "from": url}
    return None


def update_pictures(refresh: list[str] | None, remove: list[str] | None) -> int:
    pictures = read_pictures()
    names = list_picture_names(read_entries())
    unknown = {*(refresh or []), *(remove or [])} - {*names["logos"], *names["authors"]}
    if unknown:
        logging.error(f"No source nor author with this name: {', '.join(unknown)}")
        return 1
    files = list_picture_files()
    for kind, entries_by_name in names.items():
        records = pictures[kind]
        for name, entries in entries_by_name.items():
            record = records.get(name, {})
            if remove is not None:
                if name in remove:
                    records[name] = {"removed": date.today().isoformat()}
                    logging.info(f"{kind:<8}{name}: removed")
                continue
            is_wanted = (
                record.get("file") not in files
                if refresh is None
                else not refresh or name in refresh
            )
            if "removed" in record or not is_wanted:
                continue
            new_record = find_picture(kind, entries)
            if new_record:
                records[name] = new_record
            elif record.get("file") not in files:
                records.pop(name, None)
            result = new_record["from"] if new_record else "no picture found"
            logging.info(f"{kind:<8}{name}: {result}")
        # A removal is kept: the person can write another article
        pictures[kind] = {
            name: record
            for name, record in records.items()
            if name in entries_by_name or "removed" in record
        }
    for file_name in set(list_picture_files()) - list_used_pictures(pictures):
        os.remove(os.path.join(PICTURES_DIR, file_name))
    write_pictures(pictures)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("render").add_argument("--check", action="store_true")
    commands.add_parser("check").add_argument("--update", action="store_true")
    commands.add_parser("inspect").add_argument("urls", nargs="+")
    picture_options = commands.add_parser("pictures").add_mutually_exclusive_group()
    picture_options.add_argument("--refresh", nargs="*", metavar="NAME")
    picture_options.add_argument("--remove", nargs="+", metavar="NAME")
    arguments = parser.parse_args()
    if arguments.command == "render":
        return render(arguments.check)
    if arguments.command == "check":
        return check(arguments.update)
    if arguments.command == "pictures":
        return update_pictures(arguments.refresh, arguments.remove)
    return inspect(arguments.urls)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
