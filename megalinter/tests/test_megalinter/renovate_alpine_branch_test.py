import os
import re
import unittest

from megalinter import utilstest


class RenovateAlpineBranchTest(unittest.TestCase):
    def read_root_file(self, name):
        path = os.path.join(utilstest.get_root_dir(), name)
        with open(path, encoding="utf-8") as file:
            return file.read()

    def test_same_alpine_branch_as_base_image(self):
        base_images = re.findall(
            r"^FROM python:\S+-alpine(\d+\.\d+)",
            self.read_root_file("Dockerfile"),
            re.MULTILINE,
        )
        renovate_branches = re.findall(
            r"dl-cdn\.alpinelinux\.org/alpine\?branch=v(\d+\.\d+)",
            self.read_root_file("renovate.json5"),
        )
        self.assertTrue(base_images)
        self.assertTrue(renovate_branches)
        self.assertEqual(
            set(base_images),
            set(renovate_branches),
            "Run make megalinter-build to update renovate.json5",
        )
