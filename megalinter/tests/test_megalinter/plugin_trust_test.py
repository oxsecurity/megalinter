#!/usr/bin/env python3
import copy
import importlib.util
import json
import os
import unittest
from unittest import mock

import yaml
from megalinter import config, plugin_audit, plugin_factory, plugin_trust, utilstest
from megalinter.constants import PLUGIN_TRUST_DISCLAIMER

REPOSITORY_URL = "https://api.github.com/repos/owner/repo"
OWNER_URL = "https://api.github.com/users/owner"
SCORECARD_URL = "https://api.scorecard.dev/projects/github.com/owner/repo"
PLUGIN_PATH = "mega-linter-plugin-x/x.megalinter-descriptor.yml"
PLUGIN_URL = f"https://raw.githubusercontent.com/owner/repo/main/{PLUGIN_PATH}"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
COMMITS_URL = f"{REPOSITORY_URL}/commits?path={PLUGIN_PATH}&sha=main&per_page=1"
PINNED_URL = f"https://raw.githubusercontent.com/owner/repo/{COMMIT}/{PLUGIN_PATH}"
DATE = "2026-06-01"
REPOSITORY = {
    "full_name": "owner/repo",
    "created_at": "2020-01-01T00:00:00Z",
    "pushed_at": "2026-05-01T00:00:00Z",
    "archived": False,
    "license": {"spdx_id": "MIT"},
    "owner": {"login": "owner", "type": "User"},
}
DESCRIPTOR = yaml.safe_dump(
    {
        "descriptor_id": "TRUST_TEST",
        "descriptor_type": "format",
        "linters": [
            {
                "linter_name": "x-lint",
                "linter_url": "https://example.com",
                "examples": ["x-lint myfile"],
                "install": {"dockerfile": ["RUN pip install x-lint==1.0.0"]},
            }
        ],
    }
)


def fake_get(responses):
    def get(url, retries=3):
        return responses.get(url, (404, ""))

    return get


def github_responses(repository=None, owner_created_at="2015-01-01T00:00:00Z"):
    return {
        REPOSITORY_URL: (200, json.dumps(REPOSITORY | (repository or {}))),
        OWNER_URL: (200, json.dumps({"created_at": owner_created_at})),
        COMMITS_URL: (200, json.dumps([{"sha": COMMIT}])),
        SCORECARD_URL: (200, "{}"),
    }


def audit(
    api_responses,
    previous=None,
    descriptor=DESCRIPTOR,
    pinned=None,
    date=DATE,
    url=None,
):
    responses = {
        PLUGIN_URL: (200, descriptor),
        PINNED_URL: (200, descriptor if pinned is None else pinned),
    }
    return plugin_audit.audit_plugin(
        {"name": "x", "pluginUrl": url or PLUGIN_URL},
        previous,
        get=fake_get(responses),
        date=date,
        github_api=fake_get(api_responses),
    )


def findings(*commands):
    return plugin_trust.install_findings(
        {"linters": [{"install": {"dockerfile": list(commands)}}]}
    )


def load_plugins_audit_script():
    path = os.path.join(utilstest.get_root_dir(), ".automation", "plugins_audit.py")
    spec = importlib.util.spec_from_file_location("plugins_audit_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class plugin_trust_test(unittest.TestCase):
    def test_established_repository(self):
        result = audit(github_responses())
        self.assertEqual(result["flags"], ["moving_url"])
        self.assertEqual(
            result["repository_info"],
            {
                "name": "owner/repo",
                "created_at": "2020-01-01",
                "archived": False,
                "license": "MIT",
                "inactive_since": None,
                "owner_type": "User",
                "owner_created_at": "2015-01-01",
                "scorecard": True,
            },
        )
        self.assertEqual(result["pinned_url"], PINNED_URL)

    def test_repository_flags(self):
        for repository, owner_created_at, expected in [
            ({"archived": True}, "2015-01-01T00:00:00Z", "archived"),
            ({"pushed_at": "2024-01-01T00:00:00Z"}, "2015-01-01T00:00:00Z", "inactive"),
            (
                {"created_at": "2026-04-01T00:00:00Z"},
                "2015-01-01T00:00:00Z",
                "new_repository",
            ),
            ({}, "2026-04-01T00:00:00Z", "new_owner"),
            ({"license": None}, "2015-01-01T00:00:00Z", "no_license"),
        ]:
            with self.subTest(expected=expected):
                result = audit(github_responses(repository, owner_created_at))
                self.assertEqual(result["flags"], [expected, "moving_url"])

    # A push must not change the audit file, else the documentation would change every day
    def test_push_does_not_change_the_results(self):
        first = audit(github_responses())
        second = audit(
            github_responses({"pushed_at": "2026-06-01T00:00:00Z"}),
            first,
            date="2026-06-02",
        )
        self.assertIs(second, first)

    def test_unknown_repository_is_never_shown_as_clean(self):
        result = audit({})
        self.assertIsNone(result["repository_info"])
        self.assertIn("repository_unknown", result["flags"])

    def test_unread_descriptor_is_never_shown_as_clean(self):
        for url, descriptor in [
            (PLUGIN_URL, "a: ["),
            (PLUGIN_URL.replace("x.mega", "missing.mega"), DESCRIPTOR),
        ]:
            with self.subTest(url=url):
                result = audit(github_responses(), descriptor=descriptor, url=url)
                self.assertIn("install_unknown", result["flags"])

    def test_outage_keeps_the_previous_facts(self):
        first = audit(github_responses())
        self.assertIs(audit({}, first, date="2026-06-02"), first)
        # The scorecard alone can be unavailable
        responses = github_responses()
        responses[SCORECARD_URL] = (503, "")
        self.assertIs(audit(responses, first, date="2026-06-02"), first)
        # The facts of another repository are not reused
        other = copy.deepcopy(first)
        other["repository"] = "other/repo"
        self.assertIsNone(audit({}, other)["repository_info"])

    # The commit found by the API must have the audited content
    def test_pinned_url_with_other_content(self):
        result = audit(github_responses(), pinned="other: content")
        self.assertIsNone(result["pinned_url"])

    def test_changed_descriptor_does_not_keep_the_previous_pin(self):
        first = audit(github_responses())
        changed = DESCRIPTOR.replace("1.0.0", "1.0.1")
        result = audit({}, first, descriptor=changed)
        self.assertIsNone(result["pinned_url"])

    def test_token_is_sent_to_the_github_api_only(self):
        with mock.patch.object(config, "http_get_with_retry") as http_get:
            http_get.return_value = mock.Mock(status_code=200, text="{}")
            get = plugin_trust.github_api_get("secret")
            get(REPOSITORY_URL)
            self.assertEqual(
                http_get.call_args.kwargs["headers"], {"Authorization": "Bearer secret"}
            )
            for url in [SCORECARD_URL, "https://api.github.com.evil.example/repos"]:
                get(url)
                self.assertEqual(http_get.call_args.kwargs["headers"], {})

    def test_moving_urls(self):
        raw = "https://raw.githubusercontent.com/owner/repo"
        for url, moving in [
            (f"{raw}/main/{PLUGIN_PATH}", True),
            (f"{raw}/refs/heads/v1.2.3/{PLUGIN_PATH}", True),
            (f"{raw}/refs/tags/latest/{PLUGIN_PATH}", True),
            (f"{raw}/refs/tags/v1.2.3/{PLUGIN_PATH}", False),
            (f"{raw}/v1.2.3/{PLUGIN_PATH}", False),
            (f"{raw}/v1/{PLUGIN_PATH}", True),
            (f"{raw}/v1.2/{PLUGIN_PATH}", True),
            (f"{raw}/1.2.x/{PLUGIN_PATH}", True),
            (f"{raw}/{COMMIT}/{PLUGIN_PATH}", False),
            (f"https://github.com/owner/repo/blob/main/{PLUGIN_PATH}", True),
            (f"https://github.com/owner/repo/blob/{COMMIT}/{PLUGIN_PATH}", False),
            (f"https://gitlab.com/owner/repo/-/raw/main/{PLUGIN_PATH}", True),
            (f"https://gitlab.com/owner/repo/-/raw/{COMMIT}/{PLUGIN_PATH}", False),
            (f"https://gitlab.com/owner/repo/-/raw/main/1.2.3/{PLUGIN_PATH}", True),
            (f"https://gitlab.com/owner/repo/-/raw/v1.2.3/{PLUGIN_PATH}", False),
            (f"https://example.com/1.2.3/{PLUGIN_PATH}", False),
            (f"file://{PLUGIN_PATH}", False),
        ]:
            with self.subTest(url=url):
                self.assertEqual(plugin_factory.is_moving_plugin_url(url), moving)

    def test_unpinned_packages(self):
        for command in [
            "RUN pip install jupyfmt",
            "RUN pip3 install --no-cache-dir 'foo>=1.0'",
            "RUN python3 -m pip install -r requirements.txt",
            "RUN pip install git+https://github.com/owner/repo",
            "RUN npm install -g foo",
            "RUN npm install -g @scope/foo@latest",
            "RUN npm i -g foo@^1.0.0",
            "RUN gem install foo",
            "RUN go install example.com/foo@latest",
            "RUN cargo install foo",
            "RUN apk add --no-cache git && \\\n    pip install foo==1.0 bar",
            "RUN pip install 'foo==1.*'",
            "RUN pip install -r/tmp/requirements.txt",
            "RUN pip install --requirement=requirements.txt",
            "RUN npm install -g foo@1",
            "RUN npm install -g foo@1.2.x",
            "RUN npm install -g -f foo",
            "RUN npm --prefix /opt/foo install foo",
            "RUN yarn global add foo",
            "RUN go install example.com/foo@v1",
            "RUN gem install foo -v '~> 1.0'",
            "RUN gem install 'foo:>= 1.0'",
            "RUN cargo install foo --version '^1.0.0'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(findings(command), ["unpinned_package"])

    def test_pinned_packages(self):
        for command in [
            "RUN pip install --no-cache-dir \"foo==1.0.0\" 'bar[extra]==2.0'",
            "RUN /venvs/foo/bin/pip install --index-url https://pypi.org/simple foo==1.0",
            "RUN pip install --require-hashes -r requirements.txt > /dev/null 2>&1",
            f"RUN pip install git+https://github.com/owner/repo@{COMMIT}",
            "RUN pip install .",
            "RUN npm install -g --ignore-scripts @scope/foo@1.2.3",
            'RUN FOO_VERSION=1.0 && npm install -g "foo@${FOO_VERSION}"',
            "RUN gem install foo -v 1.0.0",
            "RUN export GO111MODULE=on && go install example.com/foo@v2.0.1.beta && go clean",
            "RUN cargo install --locked --version 1.0.0 foo",
            "RUN apk add --no-cache gawk",
            "RUN pip install --trusted-host pypi.example.com foo==1.0",
            "RUN npm install -g foo@v${FOO_VERSION}",
            "RUN yarn global add foo@1.2.3",
            "RUN gem install foo:1.0 && cargo install foo --version=1.0.0",
        ]:
            with self.subTest(command=command):
                self.assertEqual(findings(command), [])

    def test_downloads(self):
        for command, expected in [
            ("RUN curl -sSL https://example.com/i.sh | bash", ["pipe_to_shell"]),
            ("RUN wget -qO- https://example.com/i.sh | sudo sh", ["pipe_to_shell"]),
            ('RUN sh -c "$(curl -fsSL https://example.com/i.sh)"', ["pipe_to_shell"]),
            ("RUN bash <(curl -s https://example.com/i.sh)", ["pipe_to_shell"]),
            ("RUN wget -q https://example.com/foo", ["unverified_download"]),
            ("RUN git clone https://example.com/foo", ["unverified_download"]),
            (
                "RUN wget -q https://example.com/foo && \\\n  sha256sum -c foo.sha256",
                [],
            ),
            (
                f"RUN git clone https://example.com/foo && git checkout {COMMIT}",
                [],
            ),
            (
                f"RUN git clone https://example.com/foo && git checkout {COMMIT} && "
                "curl -o bar https://example.com/bar",
                ["unverified_download"],
            ),
            ("RUN apk add --no-cache curl git && pip install foo==1.0", []),
            ("RUN command -v curl >/dev/null || apk add wget && true", []),
            (
                "RUN apk add --no-cache curl && curl -o foo https://example.com/foo",
                ["unverified_download"],
            ),
        ]:
            with self.subTest(command=command):
                self.assertEqual(findings(command), expected)

    def test_malformed_descriptors(self):
        for descriptor in [
            None,
            [],
            {"linters": "x", "install": []},
            {"linters": [None, {"install": {"dockerfile": [1, "RUN echo 'open"]}}]},
        ]:
            with self.subTest(descriptor=descriptor):
                self.assertEqual(plugin_trust.install_findings(descriptor), [])

    def test_catalog_categories(self):
        script = load_plugins_audit_script()
        plugins = script.read_plugins()
        self.assertEqual(script.catalog_errors(plugins), [])
        without_category = [
            {key: value for key, value in plugins[0].items() if key != "category"}
        ]
        self.assertIn("category", script.catalog_errors(without_category)[0])
        unknown = [plugins[0] | {"category": "unknown"}]
        self.assertIn("unknown category", script.catalog_errors(unknown)[0])

    def test_run_warns_before_running_install_commands(self):
        events = []
        with (
            mock.patch.object(
                plugin_factory.logging,
                "warning",
                side_effect=lambda message: events.append(message),
            ),
            mock.patch.object(
                plugin_factory.subprocess,
                "run",
                side_effect=lambda *_args, **_kwargs: (
                    events.append("run") or mock.Mock(returncode=0, stdout=b"")
                ),
            ),
        ):
            plugin_factory.process_install({"dockerfile": ["RUN true"]}, None, "X")
        self.assertEqual(len(events), 2)
        self.assertIn("1 install command(s) declared by X", events[0])
        self.assertEqual(events[1], "run")

    def test_disclaimer_names_the_risks(self):
        for text in ["does not review", "run any command", "credentials"]:
            self.assertIn(text, PLUGIN_TRUST_DISCLAIMER)
