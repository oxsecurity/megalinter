import ast
import os
import unittest

from megalinter import utilstest


class BuildSchemaIdsTest(unittest.TestCase):
    # build.py needs packages that the Docker images do not contain: its source is read, not loaded
    def test_build_generates_no_schema_id(self):
        path = os.path.join(utilstest.get_root_dir(), ".automation", "build.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        lines = [
            key.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Dict)
            for key in node.keys
            if isinstance(key, ast.Constant) and key.value == "$id"
        ]
        self.assertEqual(
            lines, [], "validate_json_schemas() refuses the $id of a property"
        )
