#!/usr/bin/env python3
"""
Unit tests: server upload ids and file names must stay inside the upload folder
"""

import os
import tempfile
import unittest

from server import uploads

VALID_ID = "FILE_2de6e2b0-fa3d-11f1-9260-3b45c30000b0"


class ServerUploadsTest(unittest.TestCase):
    def test_upload_dir_of_valid_id(self):
        self.assertEqual(
            uploads.get_upload_dir(VALID_ID),
            os.path.join(uploads.UPLOAD_ROOT, VALID_ID),
        )

    def test_upload_dir_rejects_invalid_ids(self):
        for bad_id in [
            "",
            "..",
            "../..",
            "/etc",
            "FILE_/../..",
            VALID_ID + "/..",
            "../" + VALID_ID,
            VALID_ID + "\n",
            "FILE_xxx",
        ]:
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ValueError):
                    uploads.get_upload_dir(bad_id)

    def test_file_path_stays_in_upload_dir(self):
        with tempfile.TemporaryDirectory() as upload_dir:
            upload_dir = os.path.realpath(upload_dir)
            for filename in [
                "notes.txt",
                "/tmp/ISSUE2_OUTSIDE",
                "/usr/local/lib/python3.14/encodings/cp875.py",
                "../../etc/passwd",
                "..\\..\\evil.py",
                "C:\\Windows\\evil.py",
                "sub/dir/file.py",
            ]:
                with self.subTest(filename=filename):
                    path = uploads.get_upload_file_path(upload_dir, filename)
                    self.assertEqual(os.path.dirname(path), upload_dir)
                    self.assertEqual(
                        os.path.basename(path),
                        filename.replace("\\", "/").split("/")[-1],
                    )

    def test_file_path_rejects_empty_names(self):
        with tempfile.TemporaryDirectory() as upload_dir:
            for filename in ["", ".", "..", "/", "a/..", "a/"]:
                with self.subTest(filename=filename):
                    with self.assertRaises(ValueError):
                        uploads.get_upload_file_path(upload_dir, filename)


if __name__ == "__main__":
    unittest.main()
