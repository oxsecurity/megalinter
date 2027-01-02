#!/usr/bin/env python3
# The API has no authentication, and a browser of its machine can reach it: the web pages
# opened in this browser must not be able to call it

import ipaddress
import json
import logging
import re

from megalinter import config

ALLOWED_HOSTS_VARIABLE = "MEGALINTER_SERVER_ALLOWED_HOSTS"
ALLOWED_ORIGINS_VARIABLE = "MEGALINTER_SERVER_ALLOWED_ORIGINS"
HOST_HEADER_REGEX = re.compile(r"(?:\[([0-9a-f:.]+)\]|([a-z0-9._-]+))(?::[0-9]*)?")
# They change nothing, and a page can not read their answer without CORS headers
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


# ASGI middleware
class RequestGuardMiddleware:
    def __init__(self, app):
        self.app = app
        self.allowed_hosts = list_values(ALLOWED_HOSTS_VARIABLE)
        self.allowed_origins = list_allowed_origins()

    async def __call__(self, scope, receive, send):
        refusal = self.find_refusal(scope) if scope["type"] == "http" else None
        if refusal is None:
            await self.app(scope, receive, send)
            return
        status, detail = refusal
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": json.dumps({"detail": detail}).encode(),
            }
        )

    def find_refusal(self, scope) -> tuple[int, str] | None:
        headers = {
            name.decode("latin-1"): value.decode("latin-1").lower()
            for name, value in scope["headers"]
            if name in (b"host", b"origin", b"sec-fetch-site")
        }
        host = headers.get("host", "")
        if not self.is_allowed_host(host):
            logging.warning(f"[server] Request refused, unknown host: {host!r}")
            return 400, (
                "Host not allowed: add its name, without port, to "
                f"{ALLOWED_HOSTS_VARIABLE} on the server"
            )
        origin = headers.get("origin", "")
        if scope["method"] not in SAFE_METHODS and not self.is_allowed_origin(
            origin, headers.get("sec-fetch-site", ""), host
        ):
            logging.warning(f"[server] Request refused, other web site: {origin!r}")
            return 403, (
                "Web site not allowed: add its origin to "
                f"{ALLOWED_ORIGINS_VARIABLE} on the server"
            )
        return None

    # A name can be redirected to this machine by the owner of its domain (DNS rebinding),
    # not an IP address
    def is_allowed_host(self, host_header: str) -> bool:
        if "*" in self.allowed_hosts:
            return True
        match = HOST_HEADER_REGEX.fullmatch(host_header)
        if match is None:
            return False
        host = match[1] or match[2]
        return host == "localhost" or host in self.allowed_hosts or is_ip_address(host)

    # Browsers send these headers, and a page can not change them. Other clients do not
    def is_allowed_origin(self, origin: str, fetch_site: str, host: str) -> bool:
        if origin in self.allowed_origins or "*" in self.allowed_origins:
            return True
        if fetch_site:
            return fetch_site in ("same-origin", "none")
        # The scheme is not compared: a reverse proxy can receive https and send http
        return not origin or origin.partition("://")[2] == host


def is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def list_allowed_origins() -> list[str]:
    return [origin.rstrip("/") for origin in list_values(ALLOWED_ORIGINS_VARIABLE)]


def list_values(variable: str) -> list[str]:
    values = config.get(None, variable, "").lower()
    return [value for value in re.split(r"[\s,]+", values) if value]
