import importlib.util
import json
import os
import unittest
import uuid

from megalinter import config, linter_factory, utilstest


def load_selection_module():
    script = os.path.join(
        utilstest.get_root_dir(), ".automation", "select_linters_matrix.py"
    )
    spec = importlib.util.spec_from_file_location("select_linters_matrix", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SelectLintersMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.selection = load_selection_module()
        with open(cls.selection.MATRIX_FILE, encoding="utf-8") as file:
            matrix_json = json.load(file)
        cls.matrix = matrix_json["linux/amd64"]
        cls.matrix_arm = matrix_json["linux/arm64"]
        with open(cls.selection.CI_MAP_FILE, encoding="utf-8") as file:
            cls.ci_map = json.load(file)
        cls.core_subset = sorted(cls.ci_map["core_subset"])

    def select(self, changed_files, **kwargs):
        selected, _reasons = self.selection.select_linters(
            changed_files, self.matrix, self.ci_map, **kwargs
        )
        return sorted(selected)

    # GitHub starts no job at all when a matrix has more than 256 of them.
    # The BETA and DEV workflows have a matrix per platform, BETA one with every linter,
    # like deploy-RELEASE-linters.yml
    def test_linters_fit_in_github_matrix(self):
        for name, linters in (
            ("linux/amd64", self.matrix),
            ("linux/arm64", self.matrix_arm),
            ("all", set(self.matrix) | set(self.matrix_arm)),
        ):
            with self.subTest(name=name):
                self.assertLessEqual(len(linters), 256)

    def test_no_impact_files(self):
        for changed_files in (
            ["docs/index.md", "mkdocs.yml", "README.md", "CHANGELOG.md"],
            [".github/workflows/deploy-DEV.yml", ".claude/skills/build/SKILL.md"],
            ["skills/megalinter-fix/linters/python_ruff.md", ".cspell.json"],
            [".automation/build.py", ".automation/generated/linters_matrix.json"],
            ["mega-linter-runner/lib/runner.js", "server/server.py"],
            ["megalinter/tests/test_megalinter/config_test.py"],
            [
                "flavors/python/Dockerfile",
                "megalinter/descriptors/native-locks/PYTHON_RUFF.json",
            ],
            [".trivyignore", ".grype.yaml", "osv-scanner.toml", "renovate.json5"],
        ):
            with self.subTest(changed_files=changed_files):
                self.assertEqual(self.select(changed_files), [])

    def test_core_files_select_the_core_subset(self):
        for changed_file in (
            "megalinter/Linter.py",
            "megalinter/utils.py",
            "megalinter/descriptors/schemas/megalinter-descriptor.jsonschema.json",
            "Dockerfile",
            "pyproject.toml",
            "uv.lock",
            "entrypoint.sh",
            "sh/megalinter_exec.sh",
            ".github/workflows/deploy-DEV-linters.yml",
            ".automation/select_linters_matrix.py",
            ".automation/ci-core-linters.yml",
            "some-new-root-folder/file.txt",
        ):
            with self.subTest(changed_file=changed_file):
                self.assertEqual(self.select([changed_file]), self.core_subset)

    def test_descriptor_selects_its_linters(self):
        selected = self.select(
            ["megalinter/descriptors/python.megalinter-descriptor.yml"]
        )
        self.assertIn("python_ruff", selected)
        self.assertIn("python_bandit", selected)
        self.assertTrue(all(key.startswith("python_") for key in selected))

    def test_shared_definition_selects_every_extending_linter(self):
        self.assertEqual(
            self.select(["megalinter/descriptors/shared/eslint.megalinter-linter.yml"]),
            ["javascript_es", "jsx_eslint", "tsx_eslint", "typescript_es"],
        )

    def test_linter_class_selects_subclasses_too(self):
        # SalesforceCodeAnalyzerApexGuruLinter extends SalesforceCodeAnalyzerLinter
        self.assertIn(
            "salesforce_code_analyzer_apexguru",
            self.select(["megalinter/linters/SalesforceCodeAnalyzerLinter.py"]),
        )
        self.assertEqual(
            self.select(["megalinter/linters/SalesforceCodeAnalyzerApexGuruLinter.py"]),
            ["salesforce_code_analyzer_apexguru"],
        )

    def test_test_fixtures_select_the_linters_of_the_folder(self):
        self.assertEqual(
            self.select([".automation/test/shell/bash_bad_1.sh"]),
            ["bash_exec", "bash_shellcheck"],
        )
        self.assertEqual(self.select([".automation/test/unknown_folder/file.txt"]), [])

    def test_test_class_and_dockerfile_select_their_linter(self):
        self.assertEqual(
            self.select(
                [
                    "megalinter/tests/test_megalinter/linters/python_ruff_test.py",
                    "linters/yaml_yamllint/Dockerfile",
                ]
            ),
            ["python_ruff", "yaml_yamllint"],
        )

    def test_default_rules_select_their_linters(self):
        self.assertEqual(self.select(["TEMPLATES/.bandit.yml"]), ["python_bandit"])
        self.assertEqual(self.select(["TEMPLATES/unknown-rules.txt"]), [])

    # deploy-BETA-linters.yml and deploy-DEV-linters.yml give a secret only to the
    # linters of this map: a missing one would have its tests silently skipped
    def test_activation_variables_match_the_descriptors(self):
        expected = {}
        request_id = str(uuid.uuid1())
        config.init_config(request_id)
        self.addCleanup(config.delete, request_id)
        for linter in linter_factory.list_all_linters({"request_id": request_id}):
            variables = [
                rule["variable"]
                for rule in linter.activation_rules
                if rule["type"] == "variable_is_set"
            ]
            if variables and linter.name.lower() in self.matrix:
                expected[linter.name.lower()] = sorted(variables)
        self.assertNotEqual(expected, {})
        self.assertEqual(self.ci_map["activation_variables"], expected)

    def test_full_matrix_requests(self):
        self.assertEqual(
            self.select(["docs/index.md"], labels=["full-linters"]), sorted(self.matrix)
        )
        self.assertEqual(
            self.select(["docs/index.md"], commit_message="Fix\n\nFull linters"),
            sorted(self.matrix),
        )
        self.assertEqual(self.select(None), sorted(self.matrix))

    def test_dependency_updates(self):
        self.assertEqual(
            self.select(
                ["uv.lock"],
                title="chore(deps): update dependency ruff to v0.15.0",
                user="renovate[bot]",
            ),
            ["python_ruff", "python_ruff_format"],
        )
        self.assertEqual(
            self.select(
                ["megalinter/descriptors/terraform.megalinter-descriptor.yml"],
                title="chore(deps): update ghcr.io/terraform-linters/tflint docker tag to v0.60.0",
            ),
            ["terraform_tflint"],
        )
        self.assertEqual(
            self.select(
                ["pyproject.toml"],
                title="chore(deps): update dependency requests to v3",
                user="renovate[bot]",
            ),
            [],
        )

    def test_arm_jobs(self):
        linters = ["with_arm", "without_arm"]
        jobs_amd64, jobs_arm64 = self.selection.build_jobs(linters, ["with_arm"], True)
        self.assertEqual([job["linter"] for job in jobs_amd64], linters)
        self.assertEqual({job["platform"] for job in jobs_amd64}, {"linux/amd64"})
        self.assertEqual([job["linter"] for job in jobs_arm64], ["with_arm"])
        self.assertEqual({job["platform"] for job in jobs_arm64}, {"linux/arm64"})
        jobs_amd64, jobs_arm64 = self.selection.build_jobs(linters, ["with_arm"], False)
        self.assertEqual(len(jobs_amd64), 2)
        self.assertEqual(jobs_arm64, [])
