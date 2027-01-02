#!/usr/bin/env python3
"""
Unit tests for the texts of linters and LLM providers displayed in markdown

"""

import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace

from megalinter import Reporter, config
from megalinter.reporters.JiraReporter import markdown_to_jira
from megalinter.utils_markdown import (
    MAX_FENCE_LENGTH,
    build_code_block,
    sanitize_untrusted_markdown,
)
from megalinter.utils_reporter import _build_sections_content

IMAGE = "<img src=https://example.com/x.png>"


class CodeBlockTest(unittest.TestCase):
    def test_same_output_without_fence_in_the_content(self):
        for content in ("error", "a `b` ``c``\n  | d | @e <b>"):
            with self.subTest(content):
                self.assertEqual(f"```\n{content}\n```", build_code_block(content))

    def test_content_can_not_close_the_block(self):
        for run in ("```", "`````", "````text"):
            with self.subTest(run):
                lines = build_code_block(f"before\n{run}\n{IMAGE}").split("\n")
                self.assertEqual(lines[0], lines[-1])
                self.assertEqual({"`"}, set(lines[0]))
                self.assertGreater(len(lines[0]), run.count("`"))
                self.assertEqual(["before", run, IMAGE], lines[1:-1])

    def test_size_stays_bounded(self):
        content = "`" * 30000
        self.assertLess(len(build_code_block(content)), 3 * MAX_FENCE_LENGTH + 2)


class UntrustedMarkdownTest(unittest.TestCase):
    def check(self, text, expected):
        self.assertEqual(expected, sanitize_untrusted_markdown(text))

    def test_usual_answer_is_unchanged(self):
        text = (
            "### Summary\n\n1. **Unused import** (`F401`): a < b, 2 > 1, 50%\n"
            "   - remove `import os` or `<Foo>` in `@scope/pkg`\n\n"
            '```python\n@decorator\ndef f():\n    return "<b>"  # [a](b)\n```\n\n'
            "| Rule | Count |\n|------|-------|\n| `E501` | 3 |\n\n"
            "> See https://docs.astral.sh/ruff/rules/ or mail a@example.com"
        )
        self.check(text, text)

    def test_html(self):
        self.check(
            f"</details>{IMAGE}<!-- a --><https://a.example>\\<b>",
            "&lt;/details>&lt;img src=https://example.com/x.png>&lt;!-- a -->"
            "&lt;https://a.example>&lt;b>",
        )

    def test_links_show_their_target(self):
        for text, expected in (
            ("[docs](https://a.example/b)", "docs (https://a.example/b)"),
            ("[`E1`](https://a.example/b)", "`E1` (https://a.example/b)"),
            ("[https://a.example](https://a.example)", "https://a.example"),
            ("![x](https://a.example/b.png)", "x (https://a.example/b.png)"),
            ("![](https://a.example/b.png)", "https://a.example/b.png"),
            (
                "See <https://a.example/b>, (<https://a.example/@c>)",
                "See https://a.example/b, (https://a.example/%40c)",
            ),
            (
                '[x](https://a.example "title")',
                '[x&#93;(https://a.example "title")',
            ),
            ("[x](javascript:a)", "[x&#93;(javascript:a)"),
            ("[x]: https://a.example", "[x&#93;: https://a.example"),
            # Some parsers include the backslash in the URL
            (
                "[https://b.example/\\](https://a.example)",
                "[https://b.example/&#93;(https://a.example)",
            ),
        ):
            with self.subTest(text):
                self.check(text, expected)

    # Without its brackets, the label must not complete what is written before the link
    def test_labels_do_not_build_markup(self):
        link = "(https://a.example)"
        for text, expected in (
            (
                f"![x][(https://b.example/x.png)]{link}",
                f"![x]&#8203;(https://b.example/x.png) {link}",
            ),
            (
                f"[x][: https://b.example]{link}",
                f"[x]&#8203;: https://b.example {link}",
            ),
            (
                f"<[p]{link}><[img src=https://b.example/x.png]{link}>",
                f"<&#8203;p {link}><&#8203;img src=https://b.example/x.png {link}>",
            ),
            (f"&[commat;user]{link}", f"&&#8203;commat;user {link}"),
            (f"&#6[4;user]{link}", f"&#6&#8203;4;user {link}"),
            (f"See ([docs]{link})", f"See (docs {link})"),
            (
                f"``a``[`b``<b>`]{link}",
                f"``a``&#8203;`b``<b>` {link}",
            ),
            # The backtick would belong to the URL, and the tag would not be code
            (
                f"[https://b.example/`{IMAGE}`]{link}",
                "https://b.example/&#96;&lt;img src=https://example.com/x.png>&#96; "
                f"{link}",
            ),
            (
                f"https:[//b.example/`<b>`]{link}",
                f"https:&#8203;//b.example/`<b>` {link}",
            ),
        ):
            with self.subTest(text):
                self.check(text, expected)

    def test_mentions(self):
        for text in ("@user", "&#64;user", "&#x40;user", "&commat;user"):
            with self.subTest(text):
                self.check(f"_{text}_ x", "_@&#8203;user_ x")
        self.check(
            "https://a.example/@scope/pkg and [x](https://a.example/@scope)",
            "https://a.example/%40scope/pkg and x (https://a.example/%40scope)",
        )

    def test_gitlab_commands(self):
        self.check(
            "Fix it\n/merge\n  /close\nsrc/a.py",
            "Fix it\n&#47;merge\n  &#47;close\nsrc/a.py",
        )

    # Each parser ends a code span or a block at its own place in these texts
    def test_text_looking_like_code(self):
        escaped = "&lt;img src=https://example.com/x.png>"
        for text, expected in (
            # Span on two lines
            (f"`a\nb` {IMAGE} `c", f"&#96;a\nb` {IMAGE} `c"),
            # The first backtick is escaped only in the second text
            (f"\\\\` a ` {IMAGE} `", f"\\\\` a ` {escaped} &#96;"),
            (f"\\` a ` {IMAGE} `", f"\\` a ` {IMAGE} `"),
            # Cells of a table
            (
                f"|a|b|\n|---|---|\n|`|` `{IMAGE}`|",
                f"|a|b|\n|---|---|\n|&#96;|&#96; `{IMAGE}`|",
            ),
            (
                f"|a|b|\n|---\v|---\f|\n|`|` `{IMAGE}`|",
                f"|a|b|\n|---\v|---\f|\n|&#96;|&#96; `{IMAGE}`|",
            ),
            # Backtick glued to a URL
            (
                f"https://a.example/`{IMAGE}`",
                f"https://a.example/&#96;{escaped}&#96;",
            ),
            # Blocks in a list or a quote
            (f"- a ```\n{IMAGE}", f"- a &#96;&#96;&#96;\n{escaped}"),
            (f"> ~~~\n{IMAGE}", f"> &#126;&#126;&#126;\n{escaped}"),
        ):
            with self.subTest(text):
                self.check(text, expected)

    def test_code_blocks_are_closed_and_keep_their_content(self):
        for text, expected in (
            (f"```js\n{IMAGE}", f"```js\n{IMAGE}\n```"),
            (f"~~~\n```\n{IMAGE}\n~~~\na", f"````\n```\n{IMAGE}\n````\na"),
            # A line with less spaces ends the list, and the block with it
            (f"- a\n  ```\n{IMAGE}\n  ```", f"- a\n  ```\n  {IMAGE}\n  ```"),
            (f"1. a\n      ```\n      {IMAGE}", f"1. a\n   ```\n   {IMAGE}\n   ```"),
            # Block starting on the line of a list item: the text after it is not code
            (
                f"1. ```sh\n   {IMAGE}\n   ```\n2. **b**",
                f"1. &#8203;\n   ```sh\n   {IMAGE}\n   ```\n2. **b**",
            ),
            ("- ~~~\n  a\n  ~~~\nb", "- &#8203;\n  ```\n  a\n  ```\nb"),
        ):
            with self.subTest(text):
                self.check(text, expected)


class SummarySectionsTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid4())
        config.set_config(self.request_id, {})
        self.addCleanup(config.RUN_CONFIGS.pop, self.request_id)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.reporter = Reporter(
            {
                "master": SimpleNamespace(request_id=self.request_id),
                "report_folder": self.folder,
            }
        )

    def build(self, output, suggestion=None, max_chars=40000):
        os.makedirs(os.path.join(self.folder, "linters_logs"), exist_ok=True)
        log = os.path.join(self.folder, "linters_logs", "TOOL-ERROR.log")
        with open(log, "w", encoding="utf-8") as file:
            file.write(f"Linter raw log:\n{output}\n")
        linter = SimpleNamespace(
            name="TOOL",
            linter_name="tool",
            descriptor_id="TOOL",
            status="error",
            return_code=1,
            number_errors=1,
            total_number_errors=1,
            total_number_warnings=0,
            number_fixed=0,
            try_fix=False,
            files=[],
            cli_lint_mode="project",
            disable_errors_if_less_than=None,
            llm_suggestion=suggestion
            and {"linter": "TOOL", "provider": "p", "model": "m", "text": suggestion},
        )
        return _build_sections_content([linter], [], self.reporter, "", max_chars)

    def test_same_section_without_fence_in_the_output(self):
        self.assertEqual(
            "<details>\n<summary>❌ TOOL / tool - 1 error</summary>\n\n"
            "```\na.py:1: error\n```\n\n</details>\n\n",
            self.build("a.py:1: error"),
        )

    def test_output_stays_in_its_block_when_truncated(self):
        content = self.build(f"{'a' * 50}\n```\n{IMAGE}\n@user", max_chars=50)
        self.assertEqual(2, content.count("\n````\n"))
        block = content.split("\n````\n")[1]
        self.assertIn(IMAGE, block)
        self.assertIn("(Truncated to last 50 characters", block)

    def test_suggestion(self):
        for position in ("after_linter_output", "before_linter_output"):
            config.set(self.request_id, "LLM_ADVISOR_POSITION", position)
            content = self.build("error", f"{IMAGE}\n@user\n```\nx")
            with self.subTest(position):
                self.assertNotIn(IMAGE, content)
                self.assertNotIn("@user", content)
                self.assertIn("```\nx\n```\n", content)
                self.assertIn("```\nerror\n```", content)


class JiraTest(unittest.TestCase):
    def test_output_stays_in_its_block(self):
        markdown = build_code_block("a\n```\n{code}\n[~user]")
        self.assertEqual(
            "{code}\na\n```\n{ code}\n[~user]\n{code}", markdown_to_jira(markdown)
        )

    def test_untrusted_text(self):
        for text, expected in (
            (
                "[~user] [x|https://a.example]",
                "\\[~user] \\[x|https://a.example]",
            ),
            ("!https://a.example/b.png!", "\\!https://a.example/b.png!"),
            ("**[~user] {code}**", "*\\[~user] \\{code\\}*"),
            ("`[~user]`", "{{\\[~user]}}"),
            ("[&#126;user] [&#8203;~user]", "\\[~user] \\[~user]"),
            (
                "`` ` ![x](https://a.example/b.png) ` ``",
                "{{ ` ![x](https://a.example/b.png) ` }}",
            ),
            ("<b> @user [a](b)\n/close", "<b> @user [a](b)\n/close"),
            ("Done! Use [tool] and `a[0]`!", "Done! Use [tool] and {{a[0]}}!"),
        ):
            with self.subTest(text):
                self.assertEqual(
                    expected, markdown_to_jira(sanitize_untrusted_markdown(text))
                )


if __name__ == "__main__":
    unittest.main()
