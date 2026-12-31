import os
import re
import shutil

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


# An uploaded folder is not a git repository, whatever it contains: its git folders are
# removed, so that no git command reads them. The names are looked up on the disk, as git
# does, and not compared: a file system can find .git under another name (.GIT)
def remove_git_repositories(root: str) -> int:
    removed = 0
    for folder, _folders, _files in os.walk(root):
        for name in list_git_entries(folder):
            path = os.path.join(folder, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed += 1
    return removed


def list_git_entries(folder: str) -> list[str]:
    entries = []
    # Folder, or file with the path of a repository (submodule, linked worktree)
    if os.path.lexists(os.path.join(folder, ".git")):
        entries += [".git"]
    # The folder itself is laid out as a repository, like a bare one: git needs its HEAD file
    if os.path.isfile(os.path.join(folder, "HEAD")) and any(
        os.path.exists(os.path.join(folder, name)) for name in ("refs", "commondir")
    ):
        entries += ["HEAD"]
    return entries
