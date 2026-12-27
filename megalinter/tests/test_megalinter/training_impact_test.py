import importlib.util
import os
import unittest

from megalinter import utilstest

# The repository root: /tmp/lint in the Docker test image, the git checkout locally
AUTOMATION_DIR = os.path.join(utilstest.get_root_dir(), ".automation")
HAS_AUTOMATION_DIR = os.path.isdir(AUTOMATION_DIR)


def load_training_impact():
    path = os.path.join(AUTOMATION_DIR, "training_impact.py")
    spec = importlib.util.spec_from_file_location("training_impact", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


training_impact = load_training_impact() if HAS_AUTOMATION_DIR else None

MANIFEST = {
    "labs": [
        {
            "id": "lab-1-3",
            "file": "labs/en/level-1-setup-basics/1-3-set-megalinter-up.md",
            "translations": {
                "fr": {"file": "labs/fr/level-1-setup-basics/1-3-set-megalinter-up.md"}
            },
        },
        {"id": "lab-2-10", "file": "labs/en/level-2-tune-the-setup/2-10-capstone.md"},
        {"id": "lab-2-2", "file": "labs/en/level-2-tune-the-setup/2-2-native.md"},
    ],
    "reverseIndex": {
        "variables": {"NATIVE_LINTERS": ["lab-1-3", "lab-2-2"]},
        "runner_options": {"--native-setup": ["lab-1-3"]},
        "skills": {"megalinter-setup": ["lab-1-3"]},
        "linters": {"PYTHON_BANDIT": ["lab-2-10"]},
        "reporters": {"Sarif": ["lab-2-7"]},
        "hooks": {"megalinter-native-incremental": ["lab-2-8"]},
        "docs": {"install-native": ["lab-1-3"]},
        "ci": {"gitLabCI": ["lab-3-2"]},
    },
    "seeds": [{"id": "seed-bandit-1", "linter": "PYTHON_BANDIT", "labs": ["lab-2-10"]}],
}

DIFF = """diff --git a/docs/install-native.md b/docs/install-native.md
--- a/docs/install-native.md
+++ b/docs/install-native.md
@@ -17,3 +17,3 @@
-Set up with `npx mega-linter-runner@beta --native-setup`
+Set up with `npx mega-linter-runner --native-setup` and list NATIVE_LINTERS
diff --git a/skills/megalinter-setup/SKILL.md b/skills/megalinter-setup/SKILL.md
--- a/skills/megalinter-setup/SKILL.md
+++ b/skills/megalinter-setup/SKILL.md
@@ -98,1 +98,1 @@
-### Native mode (beta)
+### Native mode
diff --git a/.pre-commit-hooks.yaml b/.pre-commit-hooks.yaml
--- a/.pre-commit-hooks.yaml
+++ b/.pre-commit-hooks.yaml
@@ -62,1 +62,1 @@
-- id: megalinter-native-incremental
+- id: megalinter-native-incremental
"""


@unittest.skipUnless(HAS_AUTOMATION_DIR, "the repository is not in this image")
class TrainingImpactTest(unittest.TestCase):
    def test_extract_touched_names(self):
        touched = training_impact.extract_touched(DIFF)
        self.assertIn("NATIVE_LINTERS", touched["variables"])
        self.assertIn("--native-setup", touched["runner_options"])
        self.assertIn("install-native", touched["docs"])
        self.assertIn("megalinter-setup", touched["skills"])
        self.assertIn("megalinter-setup#native-mode-beta", touched["skills"])
        self.assertIn("megalinter-setup#native-mode", touched["skills"])
        self.assertIn("megalinter-native-incremental", touched["hooks"])

    def test_ci_documentation_page_touches_its_ci(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(touched, "docs/install-gitlab.md")
        self.assertEqual({"gitLabCI"}, touched["ci"])

    def test_reporter_file_touches_its_reporter(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(touched, "megalinter/reporters/SarifReporter.py")
        self.assertEqual({"Sarif"}, touched["reporters"])

    def test_report_names_labs_in_order_with_translations(self):
        report = training_impact.build_report(
            training_impact.extract_touched(DIFF), MANIFEST
        )
        self.assertEqual(["lab-1-3", "lab-2-2", "lab-2-8"], report["labs"])
        self.assertEqual(
            [
                "labs/en/level-1-setup-basics/1-3-set-megalinter-up.md",
                "labs/fr/level-1-setup-basics/1-3-set-megalinter-up.md",
            ],
            report["files"]["lab-1-3"],
        )
        self.assertEqual(
            ["lab-1-3", "lab-2-2"], report["impacts"]["variables"]["NATIVE_LINTERS"]
        )

    def test_skill_section_falls_back_to_the_skill(self):
        touched = training_impact.empty_touched()
        touched["skills"].add("megalinter-setup#some-section")
        impacts = training_impact.find_impacts(touched, MANIFEST)
        self.assertEqual(
            ["lab-1-3"], impacts["skills"]["megalinter-setup#some-section"]
        )

    def test_seeded_linter_is_a_silent_risk(self):
        touched = training_impact.empty_touched()
        touched["linters"].add("PYTHON_BANDIT")
        report = training_impact.build_report(touched, MANIFEST)
        self.assertEqual(["lab-2-10"], report["labs"])
        self.assertEqual("seed-bandit-1", report["silent_risks"][0]["id"])

    def test_unrelated_change_has_no_impact(self):
        diff = (
            "diff --git a/megalinter/utils.py b/megalinter/utils.py\n"
            "--- a/megalinter/utils.py\n"
            "+++ b/megalinter/utils.py\n"
            "@@ -1,1 +1,1 @@\n"
            "-    x = 1\n"
            "+    UNRELATED_CONSTANT = 2\n"
        )
        report = training_impact.build_report(
            training_impact.extract_touched(diff), MANIFEST
        )
        self.assertEqual([], report["labs"])
        self.assertEqual({}, report["impacts"])

    def test_test_files_name_linters_as_data(self):
        diff = (
            "diff --git a/megalinter/tests/test_megalinter/x_test.py"
            " b/megalinter/tests/test_megalinter/x_test.py\n"
            "--- a/megalinter/tests/test_megalinter/x_test.py\n"
            "+++ b/megalinter/tests/test_megalinter/x_test.py\n"
            "@@ -1,1 +1,1 @@\n"
            '+    linter = fake_linter("PYTHON_BANDIT", APPLY_FIXES="all")\n'
        )
        report = training_impact.build_report(
            training_impact.extract_touched(diff), MANIFEST
        )
        self.assertEqual([], report["labs"])

    def test_deleted_and_renamed_files_touch_their_old_names(self):
        diff = (
            "diff --git a/docs/install-native.md b/docs/install-native.md\n"
            "deleted file mode 100644\n"
            "--- a/docs/install-native.md\n"
            "+++ /dev/null\n"
            "@@ -1,1 +0,0 @@\n"
            "-# Native mode\n"
            "diff --git a/docs/install-gitlab.md b/docs/gitlab.md\n"
            "similarity index 100%\n"
            "rename from docs/install-gitlab.md\n"
            "rename to docs/gitlab.md\n"
        )
        touched = training_impact.extract_touched(diff)
        self.assertIn("install-native", touched["docs"])
        self.assertIn("install-gitlab", touched["docs"])
        self.assertIn("gitLabCI", touched["ci"])

    def test_removed_line_starting_with_dashes_is_content(self):
        diff = (
            "diff --git a/docs/x.md b/docs/x.md\n"
            "--- a/docs/x.md\n"
            "+++ b/docs/x.md\n"
            "@@ -1,1 +0,0 @@\n"
            "--- set NATIVE_LINTERS here\n"
        )
        touched = training_impact.extract_touched(diff)
        self.assertIn("NATIVE_LINTERS", touched["variables"])

    def test_reporter_case_differs_from_the_manifest(self):
        manifest = {"reverseIndex": {"reporters": {"GitHubComment": ["lab-1-5"]}}}
        touched = training_impact.empty_touched()
        training_impact.add_file_names(
            touched, "megalinter/reporters/GithubCommentReporter.py"
        )
        impacts = training_impact.find_impacts(touched, manifest)
        self.assertEqual(["lab-1-5"], impacts["reporters"]["GithubComment"])

    def test_descriptor_change_is_a_silent_risk_for_its_seeded_linters(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(
            touched, "megalinter/descriptors/python.megalinter-descriptor.yml"
        )
        report = training_impact.build_report(touched, MANIFEST)
        self.assertEqual("seed-bandit-1", report["silent_risks"][0]["id"])
        self.assertEqual(["lab-2-10"], report["impacts"]["linters"]["PYTHON_BANDIT"])

    def test_linter_dockerfile_and_shared_definition_touch_their_linters(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(touched, "linters/python_bandit/Dockerfile")
        training_impact.add_file_names(
            touched, "megalinter/descriptors/shared/eslint.megalinter-linter.yml"
        )
        self.assertIn("PYTHON_BANDIT", touched["linters"])
        self.assertIn("*_ES", touched["linters"])

    def test_hooks_file_change_touches_every_hook(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(touched, ".pre-commit-hooks.yaml")
        impacts = training_impact.find_impacts(touched, MANIFEST)
        self.assertEqual(["lab-2-8"], impacts["hooks"]["megalinter-native-incremental"])

    def test_ci_template_touches_its_ci(self):
        touched = training_impact.empty_touched()
        training_impact.add_file_names(
            touched,
            "mega-linter-runner/generators/mega-linter/templates/.gitlab-ci.yml",
        )
        self.assertEqual({"gitLabCI"}, touched["ci"])

    def test_lab_ids_sort_numerically(self):
        report = training_impact.affected_labs(
            {"variables": {"A": ["lab-2-10", "lab-2-2", "lab-1-3"]}}, []
        )
        self.assertEqual(["lab-1-3", "lab-2-2", "lab-2-10"], report)
