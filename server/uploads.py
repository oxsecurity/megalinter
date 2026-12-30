import os
import re

UPLOAD_ROOT = "/tmp/server-files"
FILE_UPLOAD_ID_REGEX = re.compile(
    r"^FILE_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


def get_upload_dir(file_upload_id: str) -> str:
    if not FILE_UPLOAD_ID_REGEX.fullmatch(file_upload_id):
        raise ValueError("Invalid file upload id")
    return os.path.join(UPLOAD_ROOT, file_upload_id)


def get_upload_file_path(upload_dir: str, filename: str) -> str:
    name = os.path.basename(filename.replace("\\", "/"))
    if name in ("", ".", ".."):
        raise ValueError("Invalid file name")
    file_path = os.path.realpath(os.path.join(upload_dir, name))
    if os.path.commonpath([file_path, os.path.realpath(upload_dir)]) != (
        os.path.realpath(upload_dir)
    ):
        raise ValueError("Invalid file name")
    return file_path
