#!/usr/bin/env python3
import bisect
import functools
import re

MIN_FENCE = "```"
# A longer run of backticks is shortened: the fence is written twice in comments whose size
# is limited
MAX_FENCE_LENGTH = 30
BACKTICKS_REGEX = re.compile(r"`{3,}")
LONG_BACKTICKS_REGEX = re.compile(r"`{%d,}" % MAX_FENCE_LENGTH)

FENCE_REGEX = re.compile(r"([ \t]*)(`{3,}(?=[^`]*$)|~{3,})[ \t]*([\w+#.-]*)")
# A block can start on the same line as the item of a list containing it
LIST_FENCE_REGEX = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+(?=`{3}|~{3})")
LINE_COMMAND_REGEX = re.compile(r"^([ \t]*)/(?=[A-Za-z])")
# In a table, a cell ends before a code span does. Also matches the horizontal rules
TABLE_DELIMITER_REGEX = re.compile(r"^[ \t\v\f>*+\d.)|:-]*-[ \t\v\f|:]*$", re.MULTILINE)
# Characters that would start a tag, an entity, a link, a URL or a longer run of backticks
# with the label of a link following them, once its opening bracket is removed
LABEL_GLUE_REGEX = re.compile(r"[\w<&#\]:/.`]")

BACKTICK_ENTITY = "&#96;"
# A URL goes on until the next space: the backticks glued to it do not start any code
AUTOLINK_REGEX = re.compile(r"(?:://|www\.|mailto:|xmpp:)[^ \t]*", re.IGNORECASE)
AT_PATTERN = r"(?:@|&(?:\#0*64|\#[xX]0*40|commat);)"
AT_REGEX = re.compile(AT_PATTERN)
URL_PATTERN = (
    r"https?://[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::\d+)?"
    r"(?:[/?\#](?:(?<=/)@|[^\s<>()\[\]`\\|*~\"'@])*)?"
)


# Compiled on use: it takes some milliseconds, and only the LLM Advisor needs it
@functools.cache
def _get_inline_regex() -> re.Pattern:
    return re.compile(
        rf"""
        (?P<bracket>\\?\](?=[(:]))
        |(?P<escaped>\\[^\w\s@<])
        |(?P<code>(?P<ticks>`++).+?(?<!`)(?P=ticks)(?!`))
        |(?P<open_ticks>`+)
        |(?P<tildes>~{{3,}})
        |!?\[(?P<label>(?:[^\[\]`\\<@&!~]|`[^`|]+`)*)\]\((?P<target>{URL_PATTERN})\)
        |(?P<url>(?<![^\s(])(?:{URL_PATTERN}|<{URL_PATTERN}>(?=[\s).,:;!?]|$)))
        |(?P<tag>\\?<(?=[A-Za-z/!?]))
        |(?P<mention>(?<![A-Za-z0-9]){AT_PATTERN}(?=\S)|@(?=[{{<]))
        """,
        re.VERBOSE,
    )


# A code block that its content can not close
def build_code_block(content: str, language: str = "", indent: str = "") -> str:
    fence = MIN_FENCE
    if fence in content:
        content = LONG_BACKTICKS_REGEX.sub("`" * (MAX_FENCE_LENGTH - 1), content)
        fence = "`" * (max(map(len, BACKTICKS_REGEX.findall(content))) + 1)
    return f"{indent}{fence}{language}\n{content}\n{indent}{fence}"


# Text written by someone else than MegaLinter (ex: a LLM that read the output of a linter):
# keeps the lists, tables, emphasis and code, without HTML, images, hidden link targets,
# mentions, nor commands for the platform displaying it.
# What stays unchanged because it is code is written again in a form that every parser reads
# as code: a block starting with at most 3 spaces, or a span on a single line. Any other
# backtick is replaced by its entity, so that the two can not disagree
def sanitize_untrusted_markdown(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    has_table = "|" in text and TABLE_DELIMITER_REGEX.search(text) is not None
    output = []
    position = 0
    while position < len(lines):
        line = lines[position]
        position += 1
        list_item = LIST_FENCE_REGEX.match(line)
        prefix = list_item[0] if list_item else ""
        fence = FENCE_REGEX.match(line, len(prefix))
        if fence is None:
            output.append(_sanitize_line(line, has_table))
            continue
        indent, marker, language = fence.groups()
        if prefix:
            # The block goes to its own line, where it is one even if this is not a list
            output.append(f"{prefix}&#8203;")
            indent = " " * len(prefix)
        code = []
        while position < len(lines):
            line = lines[position]
            position += 1
            if _is_closing_fence(line, marker):
                break
            code.append(line)
        block_indent = " " * min(len(indent), 3)
        output.append(
            build_code_block(
                "\n".join(
                    block_indent + _remove_indent(line, len(indent)) for line in code
                ),
                language,
                block_indent,
            )
        )
    return "\n".join(output)


def _is_closing_fence(line: str, marker: str) -> bool:
    line = line.strip(" \t")
    return len(line) >= len(marker) and line == marker[0] * len(line)


def _remove_indent(line: str, size: int) -> str:
    return line[:size].lstrip(" \t") + line[size:]


def _sanitize_line(line: str, has_table: bool) -> str:
    urls = [match.span() for match in AUTOLINK_REGEX.finditer(line)]
    line = _get_inline_regex().sub(
        lambda match: _sanitize_inline(match, has_table, urls), line
    )
    # Commands of GitLab comments (/merge, /close...)
    return LINE_COMMAND_REGEX.sub(r"\1&#47;", line)


def _sanitize_inline(match: re.Match, has_table: bool, urls: list) -> str:
    text = match[0]
    if match["code"]:
        is_split = (has_table and "|" in text) or _is_in_url(match.start(), urls)
        return _remove_code(text) if is_split else text
    if match["open_ticks"]:
        return BACKTICK_ENTITY * len(text)
    if match["tildes"]:
        return "&#126;" * len(text)
    if match["target"]:
        label = match["label"].strip()
        target = _encode_mentions(match["target"])
        if "`" in label and (
            _is_in_url(match.start(), urls) or AUTOLINK_REGEX.search(label)
        ):
            label = _remove_code(label)
        if label in ("", target):
            return target
        start = match.start()
        before = start - 1
        previous = match.string[before:start]
        separator = "&#8203;" if LABEL_GLUE_REGEX.match(previous) else ""
        return f"{separator}{label} ({target})"
    if match["url"]:
        # Without the < and > of an autolink: a bare URL would include the >
        return _encode_mentions(text.strip("<>"))
    if match["bracket"]:
        return "&#93;"
    if match["tag"]:
        return "&lt;"
    if match["mention"]:
        # An entity instead of the @ would still be a mention once rendered
        return "@&#8203;"
    return text


# The address stays the same (ex: https://www.npmjs.com/package/@scope/name)
def _encode_mentions(url: str) -> str:
    return AT_REGEX.sub("%40", url)


def _is_in_url(position: int, urls: list) -> bool:
    index = bisect.bisect_left(urls, (position,)) - 1
    return index >= 0 and position <= urls[index][1]


def _remove_code(text: str) -> str:
    return _sanitize_line(text.replace("`", BACKTICK_ENTITY), has_table=False)
