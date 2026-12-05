import importlib.util
import os
import unittest

MODULE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", ".automation", "training_impact.py"
)
spec = importlib.util.spec_from_file_location("training_impact", MODULE_PATH)
training_impact = importlib.util.module_from_spec(spec)
spec.loader.exec_module(training_impact)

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

    def test_lab_ids_sort_numerically(self):
        report = training_impact.affected_labs(
            {"variables": {"A": ["lab-2-10", "lab-2-2", "lab-1-3"]}}, []
        )
        self.assertEqual(["lab-1-3", "lab-2-2", "lab-2-10"], report)
