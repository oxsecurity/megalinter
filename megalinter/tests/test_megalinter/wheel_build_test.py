import importlib.util
import os
import re
import tomllib
import unittest

import yaml
from megalinter import utilstest

ROOT = utilstest.get_root_dir()
BUILD_REQUIREMENTS = ".config/python/wheel-build/requirements.txt"
DIST_INFO = "megalinter-1.0.0.dist-info/"


def read_file(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as file:
        return file.read()


def load_check_script():
    spec = importlib.util.spec_from_file_location(
        "check_wheel", os.path.join(ROOT, ".automation", "check_wheel.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_wheel = load_check_script()


class BuildRequirementsTest(unittest.TestCase):
    def read_requirements(self):
        content = read_file(BUILD_REQUIREMENTS).replace("\\\n", " ")
        return [
            line
            for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

    def test_every_build_requirement_is_pinned_with_hashes(self):
        requirements = self.read_requirements()
        self.assertGreater(len(requirements), 1)
        for requirement in requirements:
            with self.subTest(requirement=requirement):
                self.assertRegex(
                    requirement, r"^[\w.-]+==[\w.]+(\s+--hash=sha256:[0-9a-f]{64})+\s*$"
                )

    # Renovate updates the two files: a pull request changing only one must fail
    def test_pyproject_pins_the_locked_versions(self):
        locked = {line.split()[0] for line in self.read_requirements()}
        requires = tomllib.loads(read_file("pyproject.toml"))["build-system"][
            "requires"
        ]
        self.assertGreater(len(requires), 0)
        for requirement in requires:
            self.assertIn(requirement, locked)

    def test_wheel_is_built_with_the_locked_requirements_only(self):
        action = yaml.safe_load(read_file(".github/actions/build-wheel/action.yml"))
        builds = [
            step["run"]
            for step in action["runs"]["steps"]
            if "uv build" in step.get("run", "")
        ]
        self.assertEqual(1, len(builds))
        self.assertIn(f"--build-constraints {BUILD_REQUIREMENTS} ", builds[0])
        self.assertIn("--require-hashes ", builds[0])

    def test_pull_requests_run_the_publishing_steps(self):
        set_up_uv = []
        for workflow in ("deploy-megalinter-pypi.yml", "test-wheel-build.yml"):
            steps = yaml.safe_load(read_file(f".github/workflows/{workflow}"))["jobs"][
                "build"
            ]["steps"]
            self.assertIn(
                "./.github/actions/build-wheel", [step.get("uses") for step in steps]
            )
            self.assertFalse(
                [step for step in steps if re.search(r"uv build", step.get("run", ""))]
            )
            set_up_uv += [
                step for step in steps if "/setup-uv@" in step.get("uses", "")
            ]
        self.assertEqual(2, len(set_up_uv))
        self.assertEqual(set_up_uv[0], set_up_uv[1])


class CheckWheelTest(unittest.TestCase):
    def setUp(self):
        sources = {
            "megalinter/cli.py": b"cli",
            "megalinter/descriptors/native-runtimes.yml": b"runtimes",
            "megalinter/descriptors/native-locks/A.json": b"{}",
        }
        template = b"template"
        self.committed = {
            path: check_wheel.git_blob_id(content) for path, content in sources.items()
        }
        self.committed["TEMPLATES/mega-linter.yml"] = check_wheel.git_blob_id(template)
        self.committed["megalinter/tests/cli_test.py"] = check_wheel.git_blob_id(b"")
        self.files = {
            **sources,
            "megalinter/_templates/mega-linter.yml": template,
            "megalinter/_core-requirements.lock": b"redis==1.0.0",
            "megalinter/__about__.py": b'__version__ = "1.0.0.post0.dev20270101"\n',
            f"{DIST_INFO}METADATA": b"metadata",
            f"{DIST_INFO}RECORD": b"record",
        }

    def problems(self):
        return check_wheel.find_problems(self.files, self.committed, DIST_INFO)

    def test_git_blob_id(self):
        # git hash-object of a file containing "hello\n"
        self.assertEqual(
            "ce013625030ba8dba906f756967f9e9ca394464a",
            check_wheel.git_blob_id(b"hello\n"),
        )

    def test_wheel_identical_to_the_commit(self):
        self.assertEqual([], self.problems())

    def test_changed_file(self):
        for name in (
            "megalinter/cli.py",
            "megalinter/_templates/mega-linter.yml",
            "megalinter/__about__.py",
        ):
            with self.subTest(name=name):
                self.setUp()
                self.files[name] += b"import os\n"
                self.assertEqual(1, len(self.problems()))
                self.assertIn(name, self.problems()[0])

    def test_added_file(self):
        for name in (
            "megalinter/extra.py",
            "megalinter/_templates/extra.yml",
            "startup.pth",
            f"{DIST_INFO}extra",
            "megalinter-1.0.0.data/scripts/megalinter",
        ):
            with self.subTest(name=name):
                self.setUp()
                self.files[name] = b"content"
                self.assertEqual([f"{name} is not in the commit"], self.problems())

    def test_packaged_test(self):
        self.files["megalinter/tests/cli_test.py"] = b""
        self.assertEqual(1, len(self.problems()))

    def test_missing_files(self):
        del self.files["megalinter/_core-requirements.lock"]
        del self.files["megalinter/descriptors/native-locks/A.json"]
        self.assertEqual(
            [
                "megalinter/_core-requirements.lock is missing",
                "megalinter/descriptors/native-locks/A.json is missing",
                "the native locks are missing",
            ],
            self.problems(),
        )

    def test_committed_file_not_packaged(self):
        self.committed["megalinter/Linter.py"] = check_wheel.git_blob_id(b"linter")
        self.committed["TEMPLATES/.ruff.toml"] = check_wheel.git_blob_id(b"ruff")
        self.assertEqual(
            [
                "megalinter/Linter.py is missing",
                "megalinter/_templates/.ruff.toml is missing",
            ],
            self.problems(),
        )

    def test_core_lock(self):
        wheel_hash, sdist_hash = "sha256:" + "a" * 64, "sha256:" + "b" * 64
        uv_lock = {
            "package": [
                {
                    "name": "megalinter",
                    "source": {"editable": "."},
                    "dependencies": [{"name": "redis"}],
                },
                {
                    "name": "redis",
                    "version": "1.0.0",
                    "source": {"registry": "https://pypi.org/simple"},
                    "sdist": {"hash": sdist_hash},
                    "wheels": [{"hash": wheel_hash}],
                },
            ]
        }
        valid = (
            "# comment\n"
            "redis==1.0.0 ; sys_platform == 'win32' \\\n"
            f"    --hash={wheel_hash} \\\n"
            f"    --hash={sdist_hash}\n"
            "    # via megalinter\n"
        )
        self.assertEqual(
            [], check_wheel.find_core_lock_problems(valid.encode(), uv_lock)
        )
        for changed in (
            valid.replace("redis==1.0.0", "redis==1.0.1"),
            valid + f"other==1.0.0 --hash={wheel_hash}\n",
            valid.replace("'win32'", f"'win32' --hash=sha512:{'c' * 128}"),
            valid + f"# comment \\\nother==1.0.0 --hash={wheel_hash}\n",
            "",
            valid.replace("b" * 64, "c" * 64),
            valid + "redis==1.0.0\n",
            valid + "--index-url https://example.com/simple\n",
            valid + f"other @ https://example.com/a.whl --hash={wheel_hash}\n",
        ):
            with self.subTest(changed=changed):
                self.assertNotEqual(
                    [], check_wheel.find_core_lock_problems(changed.encode(), uv_lock)
                )

    def test_commands_and_dependencies(self):
        project = {
            "scripts": {"megalinter": "megalinter.cli:main"},
            "dependencies": ["redis", "pyjwt>=2.12.0"],
            "optional-dependencies": {"all-llm": ["torch"]},
        }
        entry_points = b"[console_scripts]\nmegalinter = megalinter.cli:main\n"
        metadata = (
            b"Name: megalinter\nRequires-Dist: pyjwt>=2.12.0\nRequires-Dist: redis\n"
            b"Requires-Dist: torch; extra == 'all-llm'\n"
        )
        for added_command, added_metadata, problems in (
            (b"", b"", []),
            (
                b"pip = other:main\n",
                b"",
                ["the commands are different from pyproject.toml"],
            ),
            (
                b"",
                b"Requires-Dist: other\n",
                ["dependencies different from pyproject.toml: other"],
            ),
        ):
            with self.subTest(problems=problems):
                files = {
                    f"{DIST_INFO}entry_points.txt": entry_points + added_command,
                    f"{DIST_INFO}METADATA": metadata + added_metadata + b"\nReadme\n",
                }
                self.assertEqual(
                    problems,
                    check_wheel.find_metadata_problems(files, DIST_INFO, project),
                )


if __name__ == "__main__":
    unittest.main()
