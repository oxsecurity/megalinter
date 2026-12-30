"""Describe HTTP status codes."""

from http import HTTPStatus


def is_successful(status_code: int) -> bool:
    """Tell whether a status code belongs to the success class."""
    return 200 <= status_code < 300


def describe_status(status_code: int) -> str:
    """Return the standard phrase of a known status code."""
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return f"Unknown status {status_code}"
