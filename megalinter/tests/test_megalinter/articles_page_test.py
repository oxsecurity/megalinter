#!/usr/bin/env python3
# Script of the update-articles skill: when an entry of docs/articles.md can be removed,
# and the page generated from the data. No network, no linter
import importlib.util
import os
import socket
import unittest
from http.client import IncompleteRead
from unittest import mock
from urllib.error import HTTPError, URLError

from megalinter import utilstest

SCRIPT_PATH = os.path.join(
    utilstest.get_root_dir(), ".claude", "skills", "update-articles", "articles.py"
)
URL = "https://example.com/megalinter"


def http_error(code):
    return HTTPError(URL, code, "error", None, None)


@unittest.skipUnless(os.path.isfile(SCRIPT_PATH), "the skill is not in this checkout")
class ArticlesPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("articles", SCRIPT_PATH)
        cls.articles = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.articles)

    def entry(self, **values):
        return {
            "type": "article",
            "title": "A title",
            "url": URL,
            "source": "Example",
            "language": "en",
            "authors": [],
            "date": "2026-05-03",
            **values,
        }

    def status(self, *answers, **values):
        with mock.patch.object(self.articles, "fetch", side_effect=answers):
            return self.articles.check_entry(self.entry(**values))[0]

    def test_data_is_valid_and_page_is_up_to_date(self):
        entries = self.articles.read_entries()
        self.assertEqual([], self.articles.find_problems(entries))
        with open(self.articles.PAGE_FILE, encoding="utf-8") as file:
            page = file.read()
        self.assertEqual(self.articles.build_page(page, entries), page)

    def test_only_a_missing_page_is_gone(self):
        unknown_domain = URLError(socket.gaierror())
        self.assertEqual("gone", self.status(http_error(404), http_error(410)))
        self.assertEqual("gone", self.status(unknown_domain, unknown_domain))
        for error in (
            http_error(403),
            http_error(429),
            TimeoutError(),
            IncompleteRead(b""),
            LookupError("unknown encoding"),
            URLError(socket.gaierror(socket.EAI_AGAIN, "try again")),
        ):
            self.assertEqual("not verified", self.status(http_error(404), error))

    def test_page_content_and_address(self):
        page = (URL, "<p>About MegaLinter</p>")
        self.assertEqual("ok", self.status(page))
        self.assertEqual("ok", self.status(http_error(403), page))
        self.assertEqual("moved", self.status((f"{URL}-2", page[1])))
        self.assertEqual("no mention", self.status((URL, f'<a href="{URL}">404</a>')))

    def test_video_status_comes_from_youtube(self):
        video = {"url": "https://www.youtube.com/watch?v=abc", "type": "video"}
        answer = ("", '{"title": "A video", "author_name": "A channel"}')
        self.assertEqual("ok", self.status(answer, **video))
        self.assertEqual("gone", self.status(http_error(404), **video))
        self.assertEqual("not verified", self.status(http_error(401), **video))
        for content in ("<html></html>", "{}"):
            self.assertEqual("not verified", self.status(("", content), **video))

    def test_invalid_data(self):
        for values in (
            {"language": "xx"},
            {"date": "03/05/2026"},
            {"date": "2026-02-30"},
            {"date": "2016-11-24"},
            {"date": "2020-09"},
            {"date": "2019"},
            {"url": f"{URL}?utm_source=x"},
            {"url": "javascript:alert(1)"},
        ):
            self.assertEqual(
                1, len(self.articles.find_problems([self.entry(**values)])), values
            )
        self.assertEqual(
            1, len(self.articles.find_problems([self.entry(), self.entry()]))
        )

    def test_dates_since_the_first_release(self):
        for value in ("", "2020", "2020-10", "2020-10-01", "2027-01-02"):
            self.assertEqual(
                [], self.articles.find_problems([self.entry(date=value)]), value
            )

    def test_only_tracking_parameters_are_removed(self):
        for query, expected in (
            ("?p=/a%20b&lang", "?p=/a%20b&lang"),
            ("?v=abc&si=x&t=10s", "?v=abc&t=10s"),
            ("?utm_source=x", ""),
        ):
            self.assertEqual(
                f"{URL}{expected}", self.articles.remove_tracking(f"{URL}{query}")
            )

    def test_text_of_the_web_is_escaped(self):
        card = self.articles.render_card(
            self.entry(title="A [link](x) <b>", source="<script>")
        )
        self.assertIn(r"A \[link\](x) &lt;b\>", card)
        self.assertIn("&lt;script&gt;", card)

    def test_heading_keeps_the_text_between_angle_brackets(self):
        self.assertEqual(
            "Lint List<String> now",
            self.articles.read_heading(
                '<h1 class="title">Lint <b>List&lt;String&gt;</b>\n now</h1>'
            ),
        )
        self.assertEqual("", self.articles.read_heading("<p>No heading</p>"))

    def test_format_date(self):
        for value, expected in (
            ("2026-12-03", "3 Dec 2026"),
            ("2026-12", "Dec 2026"),
            ("2026", "2026"),
            ("", ""),
        ):
            self.assertEqual(expected, self.articles.format_date(value))


if __name__ == "__main__":
    unittest.main()
