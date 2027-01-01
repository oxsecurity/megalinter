"""Sum up the sizes of the files of a folder."""

import logging
from pathlib import Path


def get_folder_size(folder: Path) -> int:
    """Return the size in bytes of the files directly inside a folder."""
    return sum(path.stat().st_size for path in folder.iterdir() if path.is_file())


def log_folder_size(folder: Path) -> None:
    """Log the size of a folder."""
    logging.info("%s uses %d bytes", folder, get_folder_size(folder))
