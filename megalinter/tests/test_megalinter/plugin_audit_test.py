#!/usr/bin/env python3
import json
import os
import tempfile
import unittest
from unittest import mock

import yaml
from megalinter import (
    cli,
    config,
    linter_factory,
    plugin_audit,
    plugin_factory,
    utils,
    utilstest,
)
from megalinter.native.lock import LOCK_FORMAT_VERSION, compute_spec_hash
from megalinter.native.resolve import NativeLinterSpec, resolve_native_install

# The repository root: /tmp/lint in the Docker test image, the git checkout locally
FIXTURES_DIR = os.path.join(
    utilstest.get_root_dir(), ".automation", "test", "plugin_audit"
)
BASE_URL = "https://raw.githubusercontent.com/owner/repo/main"
COMPLETE_URL = (
    f"{BASE_URL}/mega-linter-plugin-complete/complete.megalinter-descriptor.yml"
)
MINIMAL_URL = f"{BASE_URL}/mega-linter-plugin-minimal/minimal.megalinter-descriptor.yml"


def read_fixture(folder, file_name):
    with open(
        os.path.join(FIXTURES_DIR, folder, file_name), "r", encoding="utf-8"
    ) as f:
        return f.read()


def fake_get(responses):
    calls = []

    def get(url, retries=3):
        calls.append(url)
        return responses.get(url, (404, ""))

    get.calls = calls
    return get


def entry(name, url):
    return {
        "name": name,
        "description": "Test plugin",
        "docUrl": "https://example.com",
        "pluginUrl": url,
        "author": "[Someone](https://example.com)",
    }


# Audit of the complete fixture, with one change in its descriptor
def audit_complete_variant(old, new):
    text = read_fixture(
        "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
    ).replace(old, new)
    return plugin_audit.audit_plugin(
        entry("complete", COMPLETE_URL), get=fake_get({COMPLETE_URL: (200, text)})
    )


def write_complete_plugin(root, text):
    folder = os.path.join(root, "mega-linter-plugin-complete")
    os.mkdir(folder)
    path = os.path.join(folder, "complete.megalinter-descriptor.yml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def complete_lock(descriptor_text, spec_hash=None):
    descriptor = yaml.safe_load(descriptor_text)
    linter = descriptor["linters"][0]
    spec = NativeLinterSpec(descriptor["descriptor_id"], None, linter, None)
    return {
        "format": LOCK_FORMAT_VERSION,
        "linters": {
            spec.key: {
                "spec_hash": spec_hash
                or compute_spec_hash(resolve_native_install(spec))
            }
        },
    }


class plugin_audit_test(unittest.TestCase):
    def test_complete_plugin(self):
        text = read_fixture(
            "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
        )
        result = plugin_audit.audit_plugin(
            entry("complete", COMPLETE_URL),
            get=fake_get({COMPLETE_URL: (200, text)}),
            date="2026-01-01",
        )
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["errors"], [])
        self.assertEqual(plugin_audit.missing_requirements(result), [])
        linter = result["linters"]["AUDIT_TEST_AUDIT_LINT"]
        self.assertEqual(linter["native"]["status"], "ok")
        self.assertEqual(linter["sarif"], "text")
        self.assertEqual(linter["recommended_missing"], [])
        self.assertEqual(result["lock"], "none")
        self.assertEqual(
            plugin_audit.missing_recommendations(result), [(None, "native_lock")]
        )
        self.assertEqual(result["repository"], "owner/repo")
        self.assertEqual(result["last_success_at"], "2026-01-01")

    def test_minimal_plugin(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), get=fake_get({MINIMAL_URL: (200, text)})
        )
        self.assertEqual(result["status"], "incomplete")
        linter = result["linters"]["MINIMAL_TEST_MINIMAL_LINT"]
        self.assertEqual(
            linter["required_missing"], ["native_install", "sarif", "cli_lint_mode"]
        )
        self.assertEqual(linter["native"]["status"], "missing")
        self.assertIn("linter_rules_url", linter["recommended_missing"])

    def test_core_collisions(self):
        descriptor = {
            "descriptor_id": "PYTHON",
            "descriptor_type": "language",
            "linters": [
                {
                    "linter_name": "black",
                    "linter_url": "https://example.com",
                    "examples": ["black ."],
                }
            ],
        }
        result = plugin_audit.audit_descriptor(
            descriptor,
            "python.megalinter-descriptor.yml",
            plugin_audit.core_inventory(),
        )
        self.assertIn("descriptor_file_unique", result["required_missing"])
        self.assertIn(
            "linter_key_unique", result["linters"]["PYTHON_BLACK"]["required_missing"]
        )

    def test_reused_core_descriptor_id_is_allowed(self):
        descriptor = {
            "descriptor_id": "PYTHON",
            "descriptor_type": "language",
            "linters": [
                {
                    "linter_name": "my-plugin-lint",
                    "linter_url": "https://example.com",
                    "examples": ["my-plugin-lint ."],
                }
            ],
        }
        result = plugin_audit.audit_descriptor(
            descriptor, "mine.megalinter-descriptor.yml", plugin_audit.core_inventory()
        )
        self.assertEqual(result["required_missing"], [])
        self.assertNotIn(
            "linter_key_unique",
            result["linters"]["PYTHON_MY_PLUGIN_LINT"]["required_missing"],
        )

    def test_schema_errors(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        text = text.replace("descriptor_type: format", "descriptor_type: not-a-type")
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), get=fake_get({MINIMAL_URL: (200, text)})
        )
        self.assertEqual(result["status"], "invalid")
        self.assertIn("schema", result["required_missing"])
        self.assertTrue(any("descriptor_type" in error for error in result["errors"]))

    def test_invalid_yaml(self):
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL),
            get=fake_get({MINIMAL_URL: (200, "linters: [unclosed")}),
        )
        self.assertEqual(result["status"], "invalid")
        self.assertIn("schema", result["required_missing"])

    def test_invalid_native_install(self):
        result = audit_complete_variant("        - windows/amd64\n", "")
        linter = result["linters"]["AUDIT_TEST_AUDIT_LINT"]
        self.assertEqual(linter["native"]["status"], "invalid")
        self.assertIn("native_install", linter["required_missing"])
        self.assertTrue(
            any("windows/amd64" in error for error in linter["native"]["errors"])
        )

    def test_partial_native_platforms(self):
        result = audit_complete_variant(
            "        - windows/amd64\n",
            "      unsupported:\n        windows/amd64: No Windows build. Use Docker.\n",
        )
        linter = result["linters"]["AUDIT_TEST_AUDIT_LINT"]
        self.assertEqual(linter["native"]["status"], "partial")
        self.assertEqual(
            linter["native"]["unsupported"],
            {"windows/amd64": "No Windows build. Use Docker."},
        )
        self.assertEqual(result["status"], "ok")

    def test_fresh_and_stale_lock(self):
        text = read_fixture(
            "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
        )
        lock_url = plugin_audit.plugin_lock_url(COMPLETE_URL)
        self.assertTrue(lock_url.endswith("/complete.megalinter-native-lock.json"))
        fresh = plugin_audit.audit_plugin(
            entry("complete", COMPLETE_URL),
            get=fake_get(
                {
                    COMPLETE_URL: (200, text),
                    lock_url: (200, json.dumps(complete_lock(text))),
                }
            ),
        )
        self.assertEqual(fresh["lock"], "fresh")
        self.assertEqual(plugin_audit.missing_recommendations(fresh), [])
        stale = plugin_audit.audit_plugin(
            entry("complete", COMPLETE_URL),
            get=fake_get(
                {
                    COMPLETE_URL: (200, text),
                    lock_url: (200, json.dumps(complete_lock(text, "0" * 64))),
                }
            ),
        )
        self.assertEqual(stale["lock"], "stale")
        self.assertEqual(stale["status"], "incomplete")
        self.assertIn(
            "native_lock_fresh",
            stale["linters"]["AUDIT_TEST_AUDIT_LINT"]["required_missing"],
        )

    # The check must say the same as the selection of the files made by a run
    def test_linter_that_never_receives_a_file(self):
        for descriptor, linter, without_files in [
            ({"lint_all_files": True}, {"cli_lint_mode": "list_of_files"}, True),
            ({}, {"cli_lint_mode": "file", "lint_all_files": True}, True),
            # The default mode is file
            ({"lint_all_files": True}, {}, True),
            ({"file_extensions": []}, {"file_names_regex": []}, True),
            ({"file_contains_regex": ["TODO"]}, {}, True),
            ({"file_extensions": ["*"]}, {"file_extensions": []}, True),
            (
                {"lint_all_other_linters_files": True},
                {"lint_all_other_linters_files": False},
                True,
            ),
            ({"file_extensions": ["*"]}, {"cli_lint_mode": "list_of_files"}, False),
            ({}, {"file_extensions": [".txt"]}, False),
            ({"file_names_regex": ["file.*"]}, {}, False),
            ({}, {"lint_all_other_linters_files": True}, False),
        ]:
            with self.subTest(descriptor=descriptor, linter=linter):
                self.assertEqual(
                    plugin_audit.never_checks_anything(descriptor, linter),
                    without_files,
                )
                attributes = {**descriptor, **linter}
                files = utils.filter_files(
                    all_files=["file.txt"],
                    filter_regex_include=None,
                    filter_regex_exclude=[],
                    file_names_regex=attributes.get("file_names_regex", []),
                    file_extensions=attributes.get("file_extensions", []),
                    ignored_files=[],
                    lint_all_other_linters_files=attributes.get(
                        "lint_all_other_linters_files", False
                    ),
                )
                self.assertEqual(files == [], without_files)

    # Without any file, a run keeps a linter active only with lint_all_files
    def test_project_mode_needs_files_or_lint_all_files(self):
        for descriptor, linter, never_runs in [
            ({"lint_all_files": True}, {}, False),
            ({}, {"lint_all_files": True}, False),
            ({"file_extensions": [".txt"]}, {}, False),
            ({}, {}, True),
            ({"lint_all_files": True}, {"lint_all_files": False}, True),
        ]:
            with self.subTest(descriptor=descriptor, linter=linter):
                self.assertEqual(
                    plugin_audit.never_checks_anything(
                        descriptor, {"cli_lint_mode": "project", **linter}
                    ),
                    never_runs,
                )

    def test_every_linter_of_megalinter_receives_files(self):
        for descriptor_file in linter_factory.list_descriptor_files():
            descriptor = linter_factory.build_descriptor_info(descriptor_file)
            for linter in descriptor["linters"]:
                self.assertFalse(
                    plugin_audit.never_checks_anything(descriptor, linter),
                    f"{descriptor['descriptor_id']} {linter['linter_name']}",
                )

    def test_url_rules(self):
        url = "https://raw.githubusercontent.com/owner/repo/main/plugin/linter.yml"
        get = fake_get({})
        result = plugin_audit.audit_plugin(entry("bad", url), get=get)
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["required_missing"], ["url"])
        self.assertEqual(len(result["errors"]), 2)
        self.assertEqual(get.calls, [])

    def test_blob_url(self):
        blob_url = "https://github.com/owner/repo/blob/main/mega-linter-plugin-x/x.megalinter-descriptor.yml"
        self.assertEqual(
            plugin_audit.raw_descriptor_url(blob_url),
            "https://raw.githubusercontent.com/owner/repo/main/mega-linter-plugin-x/x.megalinter-descriptor.yml",
        )
        self.assertEqual(plugin_audit.github_repository(blob_url), "owner/repo")
        self.assertIsNone(
            plugin_audit.github_repository("https://gitlab.com/owner/repo/-/raw/main/x")
        )

    # A run loading a plugin of the catalog, even from a pinned raw URL, links to its page
    def test_plugin_doc_page(self):
        blob_url = "https://github.com/Owner/repo/blob/main/mega-linter-plugin-x/x.megalinter-descriptor.yml"
        pinned_url = (
            "https://raw.githubusercontent.com/owner/repo/v1.2.0"
            "/mega-linter-plugin-x/x.megalinter-descriptor.yml"
        )
        key = plugin_factory.plugin_page_key(blob_url)
        self.assertEqual(key, plugin_factory.plugin_page_key(pinned_url))
        with tempfile.TemporaryDirectory() as descriptor_dir:
            with open(
                os.path.join(descriptor_dir, plugin_factory.PLUGINS_PAGES_FILE_NAME),
                "w",
                encoding="utf-8",
            ) as f:
                json.dump({key: "x-lint"}, f)
            with mock.patch.object(
                plugin_factory.utils, "get_descriptor_dir", return_value=descriptor_dir
            ):
                self.assertEqual(plugin_factory.plugin_doc_page(pinned_url), "x-lint")
                self.assertIsNone(
                    plugin_factory.plugin_doc_page(
                        "file://mega-linter-plugin-x/x.megalinter-descriptor.yml"
                    )
                )

    @mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"})
    @mock.patch.object(plugin_factory, "process_install")
    def test_native_plugin_trust_only_allows_descriptor_loading(self, install):
        name = "complete.megalinter-descriptor.yml"
        text = read_fixture("mega-linter-plugin-complete", name)
        with (
            mock.patch.object(
                plugin_factory, "list_plugins", return_value=[COMPLETE_URL]
            ),
            mock.patch.object(config.remote_fetch, "get") as fetch,
        ):
            fetch.return_value = mock.Mock(status_code=200, content=text.encode())
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            self.assertIsNone(plugin_factory.initialize_plugins("test"))
            fetch.assert_not_called()

            os.environ["NATIVE_TRUST_REPO_COMMANDS"] = "true"
            self.assertEqual(list(plugin_factory.initialize_plugins("test")), [name])
            install.assert_not_called()

    def test_plugin_download_is_retried(self):
        name = "complete.megalinter-descriptor.yml"
        text = read_fixture("mega-linter-plugin-complete", name)
        with (
            mock.patch.object(config.time, "sleep"),
            mock.patch.object(config.remote_fetch, "get") as fetch,
        ):
            fetch.side_effect = [
                mock.Mock(status_code=503, content=b""),
                mock.Mock(status_code=200, content=text.encode()),
            ]
            self.assertEqual(plugin_factory.load_plugin(COMPLETE_URL)[0], name)

    def test_unreachable_keeps_previous_results(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        previous = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL),
            get=fake_get({MINIMAL_URL: (200, text)}),
            date="2026-01-01",
        )
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL),
            previous,
            get=fake_get({MINIMAL_URL: (503, "")}),
            date="2026-01-02",
        )
        self.assertEqual(result["status"], "unreachable")
        self.assertIn("HTTP 503", result["fetch_error"])
        self.assertEqual(result["changed_at"], "2026-01-02")
        self.assertEqual(result["last_success_at"], "2026-01-01")
        self.assertEqual(result["linters"], previous["linters"])

    def test_unreachable_without_previous_results(self):
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), get=fake_get({MINIMAL_URL: (404, "")})
        )
        self.assertEqual(result["status"], "unreachable")
        self.assertEqual(result["linters"], {})
        self.assertEqual(plugin_audit.missing_requirements(result), [])

    def test_audit_file_round_trip(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        audit = plugin_audit.audit_catalog(
            [entry("minimal", MINIMAL_URL)], get=fake_get({MINIMAL_URL: (200, text)})
        )
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plugins-audit.json")
            plugin_audit.write_audit_file(path, audit)
            with open(path, "r", encoding="utf-8") as f:
                document = json.load(f)
            self.assertEqual(document["@generated"], plugin_audit.AUDIT_FILE_HEADER)
            self.assertEqual(plugin_audit.load_audit_file(path), audit)
            self.assertEqual(plugin_audit.load_audit_file(path + ".missing"), {})

    def test_requirement_labels(self):
        for item in plugin_audit.REQUIRED_CHECKS:
            self.assertNotEqual(plugin_audit.requirement_label(item), item)
        for item in plugin_audit.RECOMMENDED_LINTER_PROPERTIES:
            self.assertNotEqual(plugin_audit.requirement_label(item), item)
        self.assertEqual(
            plugin_audit.plugin_slug("Docker Compose_Linter"), "docker-compose-linter"
        )

    def test_unchanged_results_keep_their_dates(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        get = fake_get({MINIMAL_URL: (200, text)})
        first = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), get=get, date="2026-01-01"
        )
        second = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), first, get=get, date="2026-01-02"
        )
        self.assertEqual(second["changed_at"], "2026-01-01")
        changed = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL),
            first,
            get=fake_get(
                {MINIMAL_URL: (200, text.replace("minimal-lint myfile", "other"))}
            ),
            date="2026-01-03",
        )
        self.assertEqual(changed["changed_at"], "2026-01-03")

    # The lock is optional: a failure to fetch it does not make the plugin unreachable
    def test_lock_fetch_failure(self):
        text = read_fixture(
            "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
        )
        lock_url = plugin_audit.plugin_lock_url(COMPLETE_URL)
        get = fake_get({COMPLETE_URL: (200, text), lock_url: (503, "")})
        result = plugin_audit.audit_plugin(entry("complete", COMPLETE_URL), get=get)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["lock"], "unknown")
        self.assertEqual(plugin_audit.missing_recommendations(result), [])
        self.assertEqual(get.calls, [COMPLETE_URL, lock_url])

    def test_descriptor_is_stored(self):
        text = read_fixture(
            "mega-linter-plugin-minimal", "minimal.megalinter-descriptor.yml"
        )
        result = plugin_audit.audit_plugin(
            entry("minimal", MINIMAL_URL), get=fake_get({MINIMAL_URL: (200, text)})
        )
        self.assertEqual(result["descriptor"], yaml.safe_load(text))
        json.dumps(result, sort_keys=True)


class CheckPluginCommandTest(unittest.TestCase):
    def check(self, *arguments):
        with self.assertLogs(level="INFO") as logs:
            exit_code = cli.main(["check-plugin", *arguments])
        return exit_code, "\n".join(record.getMessage() for record in logs.records)

    def check_complete_variant(self, install):
        descriptor = yaml.safe_load(
            read_fixture(
                "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
            )
        )
        linter = descriptor["linters"][0]
        linter["install"] = install
        linter["native_install"]["packages"] = ["audit-lint==1.2.3"]
        with tempfile.TemporaryDirectory() as root:
            return self.check(write_complete_plugin(root, yaml.safe_dump(descriptor)))

    def test_complete_local_plugin(self):
        exit_code, output = self.check_complete_variant(
            {"dockerfile": ["RUN pip install audit-lint==1.2.3"]}
        )
        self.assertEqual(exit_code, 0, output)
        self.assertIn("complete.megalinter-descriptor.yml: ok", output)
        self.assertNotIn("[required]", output)
        self.assertNotIn("[error]", output)

    def test_install_not_working_in_a_plugin(self):
        for install, message in [
            (
                {"dockerfile": ["ARG VERSION=1.2.3", "RUN pip install a==${VERSION}"]},
                "only supports RUN, not ARG",
            ),
            ({"pip": ["audit-lint==1.2.3"]}, "install.pip ignored for a plugin"),
        ]:
            with self.subTest(message):
                exit_code, output = self.check_complete_variant(install)
                self.assertEqual(exit_code, 1)
                self.assertIn(message, output)

    def test_missing_requirements_fail(self):
        path = os.path.join(
            FIXTURES_DIR,
            "mega-linter-plugin-minimal",
            "minimal.megalinter-descriptor.yml",
        )
        exit_code, output = self.check(f"file://{path}")
        self.assertEqual(exit_code, 1)
        self.assertIn("incomplete", output)
        self.assertIn("[required] MINIMAL_TEST_MINIMAL_LINT: SARIF output", output)
        self.assertIn("[install] A package is installed without", output)

    def test_plugin_without_files_fails(self):
        text = read_fixture(
            "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
        ).replace('file_extensions:\n  - ".audit"\n', "lint_all_files: true\n")
        self.assertIn("lint_all_files", text)
        with tempfile.TemporaryDirectory() as root:
            path = write_complete_plugin(root, text)
            result = plugin_audit.audit_local_plugin(path)
            exit_code, output = self.check(path)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(
            plugin_audit.missing_requirements(result),
            [("AUDIT_TEST_AUDIT_LINT", "files_selection")],
        )
        self.assertEqual(exit_code, 1)
        self.assertIn("[required] AUDIT_TEST_AUDIT_LINT: Selection of", output)
        self.assertIn('`file_extensions` (`["*"]` for every file)', output)

    def test_wrong_folder_and_file_name(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plugin.yml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(
                    read_fixture(
                        "mega-linter-plugin-complete",
                        "complete.megalinter-descriptor.yml",
                    )
                )
            exit_code, output = self.check("--json", path)
        result = json.loads(output)[0]
        self.assertEqual(exit_code, 1)
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["required_missing"], ["url"])
        self.assertEqual(len(result["errors"]), 2)

    def test_stale_local_lock(self):
        text = read_fixture(
            "mega-linter-plugin-complete", "complete.megalinter-descriptor.yml"
        )
        with tempfile.TemporaryDirectory() as root:
            path = write_complete_plugin(root, text)
            with open(plugin_audit.plugin_lock_url(path), "w", encoding="utf-8") as f:
                json.dump(complete_lock(text, "wrong"), f)
            result = plugin_audit.audit_local_plugin(path)
        self.assertEqual(result["lock"], "stale")
        self.assertEqual(result["status"], "incomplete")

    def test_missing_file(self):
        exit_code, output = self.check(
            "mega-linter-plugin-x/x.megalinter-descriptor.yml"
        )
        self.assertEqual(exit_code, 1)
        self.assertIn("unreachable", output)
