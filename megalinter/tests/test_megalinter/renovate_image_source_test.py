import glob
import os
import re
import unittest

from megalinter import utilstest

DESCRIPTORS_DIR = os.path.join(
    utilstest.get_root_dir(), "megalinter", "descriptors", "**", "*.yml"
)
VERSION_ARG_REGEX = re.compile(
    r"# renovate: datasource=(\S+) depName=(\S+).*\n\s*ARG (\w+_VERSION)="
)
# Only the registries named by a host (ghcr.io, quay.io...): the others are Docker Hub
IMAGE_REGEX = re.compile(
    r"\bFROM (?:--platform=\S+ )?([\w-]+(?:\.[\w-]+)+/[^\s:]+):\S*\$\{(\w+_VERSION)\}"
)


class RenovateImageSourceTest(unittest.TestCase):
    # Under two names, Renovate updates the generated Dockerfiles without their
    # descriptor, and renovate_release_cooldown.py does not check the release age
    def test_images_outside_docker_hub_have_a_single_name(self):
        images_number = 0
        for file_path in glob.glob(DESCRIPTORS_DIR, recursive=True):
            with open(file_path, encoding="utf-8") as file:
                content = file.read()
            sources = {
                arg: (datasource, dep_name)
                for datasource, dep_name, arg in VERSION_ARG_REGEX.findall(content)
            }
            for image, arg in IMAGE_REGEX.findall(content):
                images_number += 1
                with self.subTest(descriptor=os.path.basename(file_path), arg=arg):
                    self.assertEqual(("docker", image), sources.get(arg))
        self.assertGreater(images_number, 0)
