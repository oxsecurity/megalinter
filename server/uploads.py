import logging
import os
import re
import shutil
import time
import zipfile
from uuid import uuid4

from megalinter import config

UPLOAD_ROOT = "/tmp/server-files"
FILE_UPLOAD_ID_REGEX = re.compile(
    r"^FILE_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
DEFAULT_LIFETIME_SECONDS = 24 * 60 * 60
DEFAULT_MAX_SIZE_MB = 1024
DEFAULT_MAX_EXTRACTED_SIZE_MB = 4096
DEFAULT_MAX_FILES = 200_000
MEGABYTE = 1024 * 1024
# zipfile decompresses the other formats by blocks of any size: an archive of a few KB can
# fill the memory, whatever the sizes that it declares
ALLOWED_COMPRESSIONS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


class UploadRefused(Exception):
    pass


# Read from the environment only (no request id), never from the analyzed files
def get_upload_setting(name: str, default: int) -> int:
    return int(config.get(None, f"MEGALINTER_SERVER_UPLOAD_{name}", default))


def get_upload_max_size() -> int:
    return get_upload_setting("MAX_SIZE_MB", DEFAULT_MAX_SIZE_MB) * MEGABYTE


def get_upload_lifetime() -> int:
    return get_upload_setting("LIFETIME_SECONDS", DEFAULT_LIFETIME_SECONDS)


def keep_upload_after_analysis() -> bool:
    return (
        config.get(None, "MEGALINTER_SERVER_UPLOAD_KEEP_AFTER_ANALYSIS", "false")
        == "true"
    )


def get_upload_dir(file_upload_id: str) -> str:
    if not FILE_UPLOAD_ID_REGEX.fullmatch(file_upload_id):
        raise ValueError("Invalid file upload id")
    return os.path.join(UPLOAD_ROOT, file_upload_id)


# Folder to read, and to remove after its copy unless the uploads are kept. It is renamed
# first: another analysis of the same upload finds all its files, or no upload, but never an
# empty folder. It keeps the name of an upload, to be removed later if this process is killed
def take_upload(file_upload_id: str) -> str | None:
    upload_dir = get_upload_dir(file_upload_id)
    if keep_upload_after_analysis():
        return upload_dir if os.path.isdir(upload_dir) else None
    taken_dir = get_upload_dir(f"FILE_{uuid4()}")
    try:
        # Not expired during its copy
        os.utime(upload_dir)
        os.rename(upload_dir, taken_dir)
    except FileNotFoundError:
        return None
    except OSError as e:
        # Ex: volume mounted read-only in the worker. The API removes the upload later
        logging.warning(f"[server] Unable to rename {upload_dir}: {e}")
        return upload_dir
    return taken_dir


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


# zipfile never writes more than the sizes declared in the archive: checking them is enough
# for the disk
def extract_archive(archive_path: str, folder: str):
    max_files = get_upload_setting("MAX_FILES", DEFAULT_MAX_FILES)
    max_size_mb = get_upload_setting(
        "MAX_EXTRACTED_SIZE_MB", DEFAULT_MAX_EXTRACTED_SIZE_MB
    )
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            if len(members) > max_files or has_more_entries(members, max_files):
                raise UploadRefused(
                    f"it contains more than {max_files} files and folders"
                )
            if sum(member.file_size for member in members) > max_size_mb * MEGABYTE:
                raise UploadRefused(f"its content is larger than {max_size_mb} MB")
            if any(
                member.compress_type not in ALLOWED_COMPRESSIONS for member in members
            ):
                raise UploadRefused("its compression method is not deflate")
            archive.extractall(folder)
    except zipfile.BadZipFile as e:
        raise UploadRefused(f"not a valid zip archive ({e})") from e


# The folders are not always listed in the archive: a short path can create hundreds of them
def has_more_entries(members: list[zipfile.ZipInfo], limit: int) -> bool:
    tree: dict = {}
    count = 0
    for member in members:
        folder = tree
        for name in filter(None, member.filename.split("/")):
            if name not in folder:
                folder[name] = {}
                count += 1
                if count > limit:
                    return True
            folder = folder[name]
    return False


# Only called on folders created by the server. rmtree does not follow links, and refuses a
# folder replaced by a link. A file that can not be removed does not stop the others
def remove_folder(folder: str):
    errors = []
    shutil.rmtree(folder, onexc=lambda _function, _path, error: errors.append(error))
    errors = [error for error in errors if not isinstance(error, FileNotFoundError)]
    if errors:
        logging.warning(
            f"[server] {folder} is not entirely removed ({len(errors)} error(s)): "
            f"{errors[0]}"
        )


# Lists one folder, without reading the content of the ones that it contains
def remove_expired_folders(root: str, name_regex: re.Pattern, lifetime: int):
    if lifetime <= 0 or not os.path.isdir(root):
        return
    limit = time.time() - lifetime
    try:
        folders = [
            os.path.join(root, name)
            for name in filter(name_regex.fullmatch, os.listdir(root))
        ]
        # lstat: date of a link, not of its target
        expired = [folder for folder in folders if os.lstat(folder).st_mtime < limit]
    except OSError as e:
        # Ex: removed by another process after the listing. The next call tries again
        logging.warning(f"[server] Unable to look for old folders in {root}: {e}")
        return
    for folder in expired:
        logging.info(f"[server] Remove {folder}: older than {lifetime} seconds")
        remove_folder(folder)


def remove_expired_uploads():
    remove_expired_folders(UPLOAD_ROOT, FILE_UPLOAD_ID_REGEX, get_upload_lifetime())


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
