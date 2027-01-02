import contextlib
import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

from megalinter import utilstest

GHCR_PAGE = 'Total downloads</span>\n  <h3 title="{count}">1K</h3>'


def load_docker_stats():
    script = os.path.join(utilstest.get_root_dir(), ".automation", "docker_stats.py")
    spec = importlib.util.spec_from_file_location("docker_stats", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status_code=200, text="", data=None):
        self.status_code = status_code
        self.text = text
        self.data = data

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ConnectionError(f"HTTP {self.status_code}")


class DockerStatsTest(unittest.TestCase):
    def setUp(self):
        self.docker_stats = load_docker_stats()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.docker_stats.REPO_HOME = folder
        self.stats_file = os.path.join(folder, "stats.json")
        self.docker_stats.DOCKER_STATS_FILE = self.stats_file
        self.docker_stats.LINTERS_MATRIX_FILE = os.path.join(folder, "matrix.json")
        os.makedirs(os.path.join(folder, "mega-linter-runner"))
        os.makedirs(os.path.join(folder, ".automation"))
        for name in [
            "README.md",
            "mega-linter-runner/README.md",
            ".automation/build.py",
        ]:
            self.write(os.path.join(folder, name), "pulls-1.0k-blue")
        self.readme = os.path.join(folder, "README.md")
        self.write(self.stats_file, '{"all": [["2020-01-01T00:00:00", 5]]}')
        self.write(
            self.docker_stats.LINTERS_MATRIX_FILE,
            '{"linux/amd64": ["tool_a", "tool_b"]}',
        )
        # 101 repositories: the last ones are only in the second page
        repositories = [{"name": f"image-{i:03}", "pull_count": 1} for i in range(99)]
        self.repositories = [
            {"name": "aaa", "pull_count": 1},
            *repositories,
            {"name": "megalinter-only-tool_a", "pull_count": 2000},
        ]
        self.ghcr_status = 200
        self.calls = []

    def write(self, path, content):
        with open(path, "w", encoding="utf-8") as file:
            file.write(content)

    def read(self, path):
        with open(path, encoding="utf-8") as file:
            return file.read()

    def fake_get(self, url, params=None, **_kwargs):
        self.calls.append(url)
        if url.startswith(self.docker_stats.GITHUB_PACKAGES_HTML_URL):
            if url.endswith("-only-tool_b"):
                return FakeResponse(404)
            return FakeResponse(self.ghcr_status, GHCR_PAGE.format(count="1,000"))
        names = sorted(
            self.repositories,
            key=lambda repository: repository["name"],
            reverse=params["ordering"] == "-name",
        )
        return FakeResponse(
            data={"count": len(self.repositories), "results": names[:100]}
        )

    def update(self):
        session = mock.Mock(get=self.fake_get)
        with (
            mock.patch.object(
                self.docker_stats,
                "_retry_session",
                lambda: contextlib.nullcontext(session),
            ),
            mock.patch.object(
                self.docker_stats.megalinter.flavor_factory,
                "get_all_flavors",
                lambda: {"light": {}},
            ),
        ):
            self.docker_stats.update_docker_pulls_counter()

    def test_sums_the_registries(self):
        with self.assertLogs(level="WARNING") as logs:
            self.update()
        stats = json.loads(self.read(self.stats_file))
        self.assertEqual(
            {key: counts[-1][1] for key, counts in stats.items()},
            {"all": 1000, "light": 1000, "only-tool_a": 3000, "only-tool_b": 0},
        )
        self.assertEqual(stats["all"][0], ["2020-01-01T00:00:00", 5])
        self.assertIn("pulls-5.0k-blue", self.read(self.readme))
        # Image not published yet
        self.assertEqual(len(logs.output), 1)
        self.assertIn("megalinter-only-tool_b", logs.output[0])

    def test_docker_hub_is_read_by_namespace(self):
        with self.assertLogs(level="WARNING"):
            self.update()
        docker_hub_calls = [call for call in self.calls if "hub.docker.com" in call]
        self.assertEqual(len(docker_hub_calls), 6)

    # Wrong counters would be published in the documentation, and kept in the history
    def test_an_error_keeps_the_previous_counters(self):
        self.ghcr_status = 429
        previous = self.read(self.stats_file)
        with self.assertRaises(ConnectionError):
            self.update()
        self.assertEqual(self.read(self.stats_file), previous)
        self.assertIn("pulls-1.0k-blue", self.read(self.readme))

    def test_unreadable_repositories_keep_the_previous_counters(self):
        self.repositories += [
            {"name": f"image-{i}", "pull_count": 1} for i in range(200, 400)
        ]
        previous = self.read(self.stats_file)
        with self.assertRaises(ValueError):
            self.update()
        self.assertEqual(self.read(self.stats_file), previous)


if __name__ == "__main__":
    unittest.main()
