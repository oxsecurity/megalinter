#!/usr/bin/env python3
# URLs received in the requests of MegaLinter Server (repository to clone, webhook to
# call). They are chosen by the caller of the API: they must not reach the internal
# network. Not used by the other MegaLinter runs

import base64
import json
import logging
import re
import socket
import urllib.request
from urllib.parse import unquote, urlsplit

from megalinter import config
from megalinter.remote_fetch import (
    DEFAULT_PORTS,
    PublicOnlyHTTPHandler,
    PublicOnlyHTTPSHandler,
    RemoteFetchBlocked,
    build_ssl_context,
    is_blocked_ip,
    parse_legacy_ipv4,
)

ALLOWED_PRIVATE_HOSTS_VARIABLE = "MEGALINTER_SERVER_ALLOWED_PRIVATE_HOSTS"
URL_FIELDS = ("repositoryUrl", "webHookUrl")
# Sent to the caller: the reason is only logged, as it describes the internal network
REFUSED_URL_MESSAGE = (
    "must be the http(s) URL of a public host, or of a host listed in "
    f"{ALLOWED_PRIVATE_HOSTS_VARIABLE} on the server"
)
# Strict on purpose: git, curl and Python do not read ambiguous URLs the same way, so the
# host that is checked could be different from the host that is called
PRINTABLE_ASCII_REGEX = re.compile(r"[!-\[\]-~]+")
HTTP_URL_REGEX = re.compile(
    r"https?://([^/?#@]*@)?"
    r"(\[[0-9a-f:.]+\]|[a-z0-9]([a-z0-9._-]*[a-z0-9])?)"
    r"(:[0-9]{1,5})?([/?#].*)?",
    re.IGNORECASE,
)

CLONE_OPTIONS = [
    # Also disables the alternates of the dumb HTTP protocol, which can be on another host
    "-c http.followRedirects=false",
    # Git LFS downloads from the server named in the .lfsconfig of the repository, which is
    # not checked: its files stay pointers
    "-c filter.lfs.smudge=",
    "-c filter.lfs.process=",
    "-c filter.lfs.required=false",
]


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Name of the first field of the request with a refused URL
def find_refused_field(request_input) -> str | None:
    for field in URL_FIELDS:
        url = getattr(request_input, field)
        if not url:
            continue
        try:
            check_request_url(url)
        except RemoteFetchBlocked as e:
            logging.warning(f"[server] {field} refused: {e}")
            return field
    return None


# Returns the checked addresses of the host, or an empty list when the environment of the
# server allows this host: it is then used without any check of its addresses
def check_request_url(url: str) -> list[str]:
    if not PRINTABLE_ASCII_REGEX.fullmatch(url) or not HTTP_URL_REGEX.fullmatch(url):
        raise RemoteFetchBlocked("not a valid http(s) URL")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port or DEFAULT_PORTS[parts.scheme]
    except ValueError as e:
        raise RemoteFetchBlocked("not a valid http(s) URL") from e
    if is_allowed_private_host(host):
        return []
    addresses = resolve_host(host, port)
    for address in addresses:
        if is_blocked_ip(address):
            raise RemoteFetchBlocked(
                f"{host} is {address}, which is not a public address"
            )
    return addresses


# Read from the environment only (no request id), never from the analyzed repository.
# Not config.get_list: it reads an IPv6 address in brackets, as in a URL, as invalid JSON
def is_allowed_private_host(host: str) -> bool:
    allowed_hosts = config.get(None, ALLOWED_PRIVATE_HOSTS_VARIABLE, "")
    return host in re.split(r"[\s,\"\[\]]+", allowed_hosts.lower())


def resolve_host(host: str, port: int) -> list[str]:
    legacy_ipv4 = parse_legacy_ipv4(host)
    if legacy_ipv4 is not None:
        return [legacy_ipv4]
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    # UnicodeError: a part of the name is too long
    except (OSError, UnicodeError) as e:
        raise RemoteFetchBlocked(f"{host} can not be resolved ({e})") from e
    return list(dict.fromkeys(str(result[4][0]) for result in results))


# Options of git clone. They are also stored in the configuration of the clone, so that a
# later fetch (list of updated files) is protected too
def build_clone_options(url: str, addresses: list[str]) -> list[str]:
    options = [*CLONE_OPTIONS]
    parts = urlsplit(url)
    host = parts.hostname or ""
    is_ip_address = ":" in host or parse_legacy_ipv4(host) is not None
    if addresses and not is_ip_address:
        port = parts.port or DEFAULT_PORTS[parts.scheme]
        pinned = ",".join(f"[{ip}]" if ":" in ip else ip for ip in addresses)
        options.append(f"-c http.curloptResolve={host}:{port}:{pinned}")
    return options


# Without redirects, without the token of WEBHOOK_REPORTER_BEARER_TOKEN, and with a check
# of the address actually connected to, before the request is sent to it.
# An answer other than 2xx raises an HTTPError
def post_json(url: str, payload: object, timeout: int):
    handlers: list = [NoRedirectHandler()]
    context = build_ssl_context()
    if check_request_url(url):
        handlers += [PublicOnlyHTTPHandler(), PublicOnlyHTTPSHandler(context=context)]
    else:
        handlers += [urllib.request.HTTPSHandler(context=context)]
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        # Some web application firewalls refuse the default value of urllib
        "User-Agent": "MegaLinter",
    }
    # urllib does not support credentials in the URL
    parts = urlsplit(url)
    credentials, _, host = parts.netloc.rpartition("@")
    if credentials:
        encoded = base64.b64encode(unquote(credentials).encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    request = urllib.request.Request(
        parts._replace(netloc=host).geturl(),
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.build_opener(*handlers).open(request, timeout=timeout):
        pass
