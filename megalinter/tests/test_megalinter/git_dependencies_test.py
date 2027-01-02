#!/usr/bin/env python3
# The dependencies installed from git are declared twice: in requirements.txt (documentation
# workflows) and in pyproject.toml (hatch environments). Both must use the same commit
import os
import re
import unittest

from megalinter import utilstest

GIT_DEPENDENCY = re.compile(
    r"""^\s*["']?(?P<name>[A-Za-z0-9_.-]+) @ git\+(?P<url>https://[^@\s"']+)@(?P<ref>[^\s"',]+)""",
    re.MULTILINE,
)


class GitDependenciesTest(unittest.TestCase):
    def read_git_dependencies(self, *path):
        file_path = os.path.join(utilstest.get_root_dir(), *path)
        with open(file_path, encoding="utf-8") as file:
            content = file.read()
        dependencies = {
            match["name"]: (match["url"], match["ref"])
            for match in GIT_DEPENDENCY.finditer(content)
        }
        # None is missed by the regular expression above
        self.assertEqual(content.count("git+"), len(dependencies), file_path)
        return dependencies

    def test_same_pinned_commit_in_both_files(self):
        requirements = self.read_git_dependencies(
            ".config", "python", "dev", "requirements.txt"
        )
        pyproject = self.read_git_dependencies("pyproject.toml")
        self.assertIn("mike", requirements)
        self.assertEqual(requirements, pyproject)
        for name, (_url, ref) in requirements.items():
            # A tag or a branch can be moved to another commit
            self.assertRegex(ref, r"^[0-9a-f]{40}$", name)


if __name__ == "__main__":
    unittest.main()
