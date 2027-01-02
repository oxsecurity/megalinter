#!/usr/bin/env python3
# Script of the update-articles skill: when an entry of docs/articles.md can be removed,
# and the page generated from the data. No network, no linter
import importlib.util
import io
import os
import re
import socket
import tempfile
import unittest
from http.client import IncompleteRead
from unittest import mock
from urllib.error import HTTPError, URLError

from megalinter import utilstest

SCRIPT_PATH = os.path.join(
    utilstest.get_root_dir(), ".claude", "skills", "update-articles", "articles.py"
)
URL = "https://example.com/megalinter"
NO_PICTURES: dict = {"authors": {}, "logos": {}}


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
        pictures = self.articles.read_pictures()
        self.assertEqual([], self.articles.find_problems(entries))
        self.assertEqual([], self.articles.find_picture_problems(entries, pictures))
        with open(self.articles.PAGE_FILE, encoding="utf-8") as file:
            page = file.read()
        self.assertEqual(self.articles.build_page(page, entries, pictures), page)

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
            self.entry(
                title="A [link](x) <b>",
                source="<script>",
                authors=[{"name": "<i>", "url": 'https://example.com/"x'}],
            ),
            NO_PICTURES,
        )
        self.assertIn(r"A \[link\](x) &lt;b\>", card)
        self.assertIn("&lt;script&gt;", card)
        self.assertIn('href="https://example.com/&quot;x"', card)
        self.assertNotIn("<i>", card)

    def test_words_of_a_card_are_separated_for_the_search(self):
        card = self.articles.render_card(
            self.entry(authors=[{"name": "Ann Lee"}]), NO_PICTURES
        )
        text = re.sub(r"<[^>]+>", "", card)
        self.assertIn("E Article · English Example", text)
        self.assertIn("AL Ann Lee 3 May 2026", text)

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

    def encode(self, color="red", size=(200, 100), image_format="PNG", **options):
        image = self.pillow.new("RGB", size, color)
        # More than 4 colors, unlike a generated picture
        for index in range(8):
            image.paste((index * 30, 0, 0), (index, 0, index + 1, 1))
        output = io.BytesIO()
        image.save(output, image_format, **options)
        return output.getvalue()

    def use_pictures(self, entries, pictures=NO_PICTURES):
        pillow = importlib.util.find_spec("PIL")
        if not pillow:
            self.skipTest("Pillow is not installed")
        self.pillow = importlib.import_module("PIL.Image")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in (
            ("DATA_FILE", os.path.join(folder.name, "articles.json")),
            ("PICTURES_FILE", os.path.join(folder.name, "pictures.json")),
            ("PICTURES_DIR", os.path.join(folder.name, "pictures")),
        ):
            patch = mock.patch.object(self.articles, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.articles.write_entries(entries)
        self.articles.write_pictures(pictures)

    def update(self, page="", picture=None, refresh=None, remove=None):
        # The answer of every page, then the one of every picture
        opener = mock.MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.read.return_value = self.encode() if picture is None else picture
        with (
            mock.patch.object(self.articles, "fetch", return_value=(URL, page)),
            mock.patch.object(self.articles, "build_opener", return_value=opener),
        ):
            self.assertEqual(0, self.articles.update_pictures(refresh, remove))
        self.requested = [call.args[0].full_url for call in opener.open.call_args_list]
        entries, pictures = self.articles.read_entries(), self.articles.read_pictures()
        self.assertEqual([], self.articles.find_picture_problems(entries, pictures))
        return pictures

    def test_pictures_are_collected_once_and_removed_for_ever(self):
        entry = self.entry(authors=[{"name": "Ann Lee", "url": "https://github.com/a"}])
        self.use_pictures([entry])
        page = '<link rel="icon" href="/icon.png" sizes="192x192">'
        pictures = self.update(page)
        self.assertEqual("https://example.com/icon.png", self.requested[1])
        self.assertEqual("https://github.com/a.png", self.requested[0])
        card = self.articles.render_card(entry, pictures)
        self.assertEqual(2, card.count('class="off-glb"'))
        self.update(page)
        self.assertEqual([], self.requested)
        pictures = self.update(page, remove=["Ann Lee"])
        self.assertEqual(["removed"], list(pictures["authors"]["Ann Lee"]))
        self.assertEqual(1, len(self.articles.list_picture_files()))
        self.assertIn(">AL<", self.articles.render_card(entry, pictures))
        for refresh in (None, [], ["Ann Lee"]):
            pictures = self.update(page, refresh=refresh)
            self.assertNotIn("https://github.com/a.png", self.requested)
        # The removal is kept without any entry, the picture of the site is not
        self.articles.write_entries([])
        pictures = self.update()
        self.assertEqual(["Ann Lee"], list(pictures["authors"]))
        self.assertEqual({}, pictures["logos"])
        self.assertEqual([], self.articles.list_picture_files())

    def test_failed_refresh_keeps_the_picture(self):
        self.use_pictures([self.entry()])
        page = '<link rel="icon" href="/icon.png">'
        self.assertEqual(
            self.update(page), self.update(page, picture=b"<svg/>", refresh=[])
        )
        self.assertEqual(1, self.articles.update_pictures(None, ["Unknown"]))

    def test_picture_files_are_checked(self):
        self.use_pictures([self.entry()])
        pictures = self.update('<link rel="icon" href="/icon.png">')
        folder = self.articles.PICTURES_DIR
        file = os.path.join(folder, pictures["logos"]["Example"]["file"])

        def count_problems(entries):
            return len(self.articles.find_picture_problems(entries, pictures))

        self.assertEqual(1, count_problems([self.entry(source="Other")]))
        with open(file, "w", encoding="utf-8") as picture:
            picture.write("<svg/>")
        self.assertEqual(1, count_problems([self.entry()]))
        os.rename(file, os.path.join(folder, "other.webp"))
        self.assertEqual(2, count_problems([self.entry()]))

    def test_author_picture_carries_the_name_of_the_author(self):
        page = "".join(
            f'<img src="/{index}.png" alt="{alt}">'
            for index, alt in enumerate(
                ("Ann Lee", "Picture of Ann Lee", "Ann Lee at work", "Bob", "")
            )
        )
        found = ["https://example.com/0.png", "https://example.com/1.png"]
        linkedin = "https://www.linkedin.com/in/ann"
        for profile, expected in (
            ("", found),
            (linkedin, found),
            ("https://blog.example.com/ann", found * 2),
            ("https://ann.github.io/", ["https://github.com/ann.png", *found]),
            ("https://company.github.io/authors/ann", found * 2),
        ):
            entry = self.entry(authors=[{"name": "Ann Lee", "url": profile}])
            with mock.patch.object(
                self.articles, "fetch", return_value=(URL, page)
            ) as fetch:
                urls = list(self.articles.list_author_pictures(entry))
            self.assertEqual(expected, urls, profile)
            self.assertNotIn(linkedin, [call.args[0] for call in fetch.mock_calls])

    def list_logos(self, page):
        with mock.patch.object(self.articles, "fetch", return_value=(URL, page)):
            return list(self.articles.list_logos(self.entry()))

    def test_largest_icons_come_first(self):
        icons = (("16x16 32x32", "a"), ("512x512", "b"), ("180x180", "c"), ("", "d"))
        page = "".join(
            f'<link rel="icon" sizes="{sizes}" href="/{name}.png">'
            for sizes, name in icons
        )
        self.assertEqual(
            [f"https://example.com/{name}.png" for name in ("c", "b", "a")],
            self.list_logos(page)[:3],
        )

    def test_invalid_page_does_not_stop_the_command(self):
        page = (
            '<link rel="icon" href="http://[bad"><img alt="Ann Lee" src="//[x]/a">'
            '<link rel="icon" href="/icon.png"><![bad[ x'
        )
        logos = self.list_logos(page)
        self.assertIn("https://example.com/icon.png", logos)
        entry = self.entry(authors=[{"name": "Ann Lee"}])
        with mock.patch.object(self.articles, "fetch", return_value=(URL, page)):
            self.assertEqual([""], list(self.articles.list_author_pictures(entry)))
        for url in ("", "https://[bad"):
            self.assertIsNone(self.articles.download_picture(url, True))

    def test_only_https_pictures_are_downloaded(self):
        for url in (
            "http://example.com/a.png",
            "data:image/png;base64,AAAA",
            "https://media.licdn.com/a.png",
            "https://miro.medium.com/v2/1*dmbNkD5D-u45r44go_cf0g.png",
        ):
            with mock.patch.object(self.articles, "build_opener") as opener:
                self.assertIsNone(self.articles.download_picture(url, True))
            opener.assert_not_called()
        handler = self.articles.HttpsRedirectHandler()
        with self.assertRaises(URLError):
            handler.redirect_request(None, None, 302, "", {}, "http://example.com/")

    def test_pictures_are_encoded_again(self):
        self.use_pictures([])
        encode = self.articles.encode_picture
        exif = self.pillow.Exif()
        exif[0x010F] = "Camera"
        photo = self.encode(image_format="JPEG", exif=exif)
        for is_author, size in ((True, (96, 96)), (False, (96, 48))):
            content = encode(photo, is_author)
            with self.pillow.open(io.BytesIO(content)) as image:
                self.assertEqual(("WEBP", size), (image.format, image.size))
                self.assertNotIn("exif", image.info)
        for content in (b"<svg></svg>", b"", self.encode(size=(20, 20)), photo[:300]):
            self.assertIsNone(encode(content, False))
        with mock.patch.object(self.articles, "MAX_PICTURE_PIXELS", 100):
            self.assertIsNone(encode(photo, False))
        # Generated picture of an account without one: 2 colors
        generated = self.pillow.new("RGB", (100, 100), "white")
        generated.paste("green", (0, 0, 50, 50))
        output = io.BytesIO()
        generated.save(output, "PNG")
        self.assertIsNone(encode(output.getvalue(), True))
        self.assertIsNotNone(encode(output.getvalue(), False))


if __name__ == "__main__":
    unittest.main()
