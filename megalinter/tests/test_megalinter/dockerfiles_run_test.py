import glob
import os
import re
import unittest

from megalinter import utilstest

ROOT = os.path.normpath(utilstest.get_root_dir())
DOCKERFILES = [
    file
    for pattern in ("Dockerfile", "flavors/*/Dockerfile", "linters/*/Dockerfile")
    for file in glob.glob(os.path.join(ROOT, pattern))
]


@unittest.skipUnless(DOCKERFILES, "the Dockerfiles are not in the Docker image")
class DockerfilesRunTest(unittest.TestCase):
    def test_a_failed_install_is_never_ignored(self):
        """In "install A && set -eu; install B", the build goes on when A fails"""
        chained = []
        for dockerfile in DOCKERFILES:
            with open(dockerfile, encoding="utf-8") as file:
                for number, line in enumerate(file, start=1):
                    if re.search(r"&&\s*set\s+-", line) and not line.startswith("#"):
                        chained.append(f"{os.path.relpath(dockerfile, ROOT)}:{number}")
        self.assertEqual([], chained)
