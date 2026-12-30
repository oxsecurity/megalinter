import functools
import http.client
import ipaddress
import logging
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections import namedtuple
from urllib.parse import urlsplit

FETCH_TIMEOUT_SECONDS = 30
FETCH_ATTEMPTS = 3
UNREACHABLE_HOSTS: set[str] = set()
ALLOWED_SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}
NAT64_NETWORK = ipaddress.ip_network("64:ff9b::/96")
IPV4_COMPATIBLE_NETWORK = ipaddress.ip_network("::/96")

FetchResponse = namedtuple("FetchResponse", ["status_code", "content"])


class RemoteFetchBlocked(Exception):
    pass


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, check_public=True):
        super().__init__()
        self.check_public = check_public

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self.check_public:
            check_public_url(newurl)
        new_request = super().redirect_request(req, fp, code, msg, headers, newurl)
        # Unlike requests, urllib keeps the credentials when a redirect leaves the
        # host, or downgrades to http
        if new_request is not None and not same_origin_or_upgrade(req.full_url, newurl):
            new_request.remove_header("Authorization")
        return new_request


class PeerCheckMixin:
    def __init__(self, *args, check_peer=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.check_peer = check_peer

    def connect(self):
        super().connect()
        if self.check_peer:
            check_connected_peer(self.sock)


class PublicOnlyHTTPConnection(PeerCheckMixin, http.client.HTTPConnection):
    pass


class PublicOnlyHTTPSConnection(PeerCheckMixin, http.client.HTTPSConnection):
    pass


class PublicOnlyHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(
            functools.partial(
                PublicOnlyHTTPConnection, check_peer=not request_is_proxied(req)
            ),
            req,
        )


class PublicOnlyHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(
            functools.partial(
                PublicOnlyHTTPSConnection, check_peer=not request_is_proxied(req)
            ),
            req,
            context=self._context,
        )


# The whole body is read before the file is opened: an interrupted download must not
# leave a truncated configuration file behind.
# A missing file is a normal answer (the linter has no rules file there): it is not retried.
# Each linter looks for its files: only the first one waits for a server that is down
def fetch_to_file(url, path, allow_private=False):
    host = urlsplit(url).netloc
    attempts = 1 if host in UNREACHABLE_HOSTS else FETCH_ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            with open_url(url, allow_private=allow_private) as response:
                content = response.read()
            UNREACHABLE_HOSTS.discard(host)
            break
        except (OSError, http.client.HTTPException) as e:
            if not is_transient_error(e):
                # The server answered: it is up again
                UNREACHABLE_HOSTS.discard(host)
                raise
            if attempt == attempts:
                UNREACHABLE_HOSTS.add(host)
                raise
            delay = 2 ** (attempt - 1)
            logging.warning(
                f"[config] Attempt {attempt}/{attempts} to fetch {url} failed ({e}); "
                f"retrying in {delay}s"
            )
            time.sleep(delay)
    with open(path, "wb") as out_file:
        out_file.write(content)


# HTTPError is an OSError: network errors have no status code
def is_transient_error(error):
    status = getattr(error, "code", None)
    return not isinstance(status, int) or status == 429 or status >= 500


def get(url, headers=None, allow_private=False, timeout=FETCH_TIMEOUT_SECONDS):
    try:
        with open_url(url, headers, allow_private, timeout) as response:
            return FetchResponse(response.status, response.read())
    except urllib.error.HTTPError as e:
        return FetchResponse(e.code, e.read())


def open_url(url, headers=None, allow_private=False, timeout=FETCH_TIMEOUT_SECONDS):
    request = urllib.request.Request(url, headers=headers or {})
    context = build_ssl_context()
    if allow_private:
        check_http_url(url)
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            SafeRedirectHandler(check_public=False),
        )
    else:
        check_public_url(url)
        opener = urllib.request.build_opener(
            PublicOnlyHTTPHandler(),
            PublicOnlyHTTPSHandler(context=context),
            SafeRedirectHandler(),
        )
    return opener.open(request, timeout=timeout)


# urllib ignores the CA bundle variables of requests, that EXTENDS and PLUGINS
# downloads honored before (TLS interception proxies); SSL_CERT_FILE / SSL_CERT_DIR
# are honored by the default context
def build_ssl_context():
    for var_name in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        bundle = os.environ.get(var_name, "")
        if bundle and os.path.isdir(bundle):
            return ssl.create_default_context(capath=bundle)
        if bundle and os.path.isfile(bundle):
            return ssl.create_default_context(cafile=bundle)
    return ssl.create_default_context()


def same_origin_or_upgrade(url, new_url):
    old_parts = urlsplit(url)
    new_parts = urlsplit(new_url)
    if old_parts.hostname != new_parts.hostname:
        return False
    old_port = old_parts.port or DEFAULT_PORTS.get(old_parts.scheme)
    new_port = new_parts.port or DEFAULT_PORTS.get(new_parts.scheme)
    if old_parts.scheme == new_parts.scheme:
        return old_port == new_port
    return (
        old_parts.scheme == "http"
        and new_parts.scheme == "https"
        and old_port == 80
        and new_port == 443
    )


# urllib also opens file:, ftp: and data: URLs
def check_http_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES or not parts.hostname:
        raise RemoteFetchBlocked(f"{url} is not an http(s) URL")


def check_public_url(url):
    check_http_url(url)
    parts = urlsplit(url)
    host = parts.hostname
    legacy_ipv4 = parse_legacy_ipv4(host)
    if legacy_ipv4 is not None and is_blocked_ip(legacy_ipv4):
        raise RemoteFetchBlocked(
            f"{host} is {legacy_ipv4}, which is not a public address"
        )
    try:
        addresses = socket.getaddrinfo(
            host, parts.port or DEFAULT_PORTS[parts.scheme], type=socket.SOCK_STREAM
        )
    except socket.gaierror:
        # Behind a proxy the name is resolved remotely: refuse instead of bypassing,
        # so a private address can never be reached through the proxy
        raise RemoteFetchBlocked(
            f"{host} could not be resolved to a public address"
        ) from None
    for address in addresses:
        if is_blocked_ip(address[4][0]):
            raise RemoteFetchBlocked(
                f"{host} resolves to {address[4][0]}, which is not a public address"
            )


def parse_legacy_ipv4(host):
    try:
        return socket.inet_ntoa(socket.inet_aton(host))
    except OSError:
        return None


def check_connected_peer(sock):
    peer = sock.getpeername()[0]
    if is_blocked_ip(peer):
        sock.close()
        raise RemoteFetchBlocked(f"connected to {peer}, which is not a public address")


def is_blocked_ip(value):
    address = ipaddress.ip_address(value.split("%")[0])
    if address.version == 6:
        embedded = embedded_ipv4(address)
        if embedded is not None:
            address = embedded
    return not address.is_global or address.is_multicast


def embedded_ipv4(address):
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    if address.teredo is not None:
        return address.teredo[1]
    if address in NAT64_NETWORK or address in IPV4_COMPATIBLE_NETWORK:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return None


def is_proxied(scheme, host):
    return bool(urllib.request.getproxies().get(scheme)) and not (
        urllib.request.proxy_bypass(host)
    )


def request_is_proxied(req):
    return is_proxied(req.type, urlsplit(req.full_url).hostname or "")
