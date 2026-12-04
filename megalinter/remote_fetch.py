import functools
import http.client
import ipaddress
import shutil
import socket
import urllib.error
import urllib.request
from collections import namedtuple
from urllib.parse import urlsplit

FETCH_TIMEOUT_SECONDS = 30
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
        # Unlike requests, urllib keeps the credentials when a redirect leaves the host
        if (
            new_request is not None
            and urlsplit(newurl).hostname != urlsplit(req.full_url).hostname
        ):
            new_request.remove_header("Authorization")
        return new_request


class PublicOnlyHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, check_peer=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.check_peer = check_peer

    def connect(self):
        super().connect()
        if self.check_peer:
            check_connected_peer(self.sock)


class PublicOnlyHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, check_peer=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.check_peer = check_peer

    def connect(self):
        super().connect()
        if self.check_peer:
            check_connected_peer(self.sock)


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


def fetch_to_file(url, path, allow_private=False):
    with (
        open_url(url, allow_private=allow_private) as response,
        open(path, "wb") as out_file,
    ):
        shutil.copyfileobj(response, out_file)


def get(url, headers=None, allow_private=False, timeout=FETCH_TIMEOUT_SECONDS):
    try:
        with open_url(url, headers, allow_private, timeout) as response:
            return FetchResponse(response.status, response.read())
    except urllib.error.HTTPError as e:
        return FetchResponse(e.code, e.read())


def open_url(url, headers=None, allow_private=False, timeout=FETCH_TIMEOUT_SECONDS):
    request = urllib.request.Request(url, headers=headers or {})
    if allow_private:
        opener = urllib.request.build_opener(SafeRedirectHandler(check_public=False))
    else:
        check_public_url(url)
        opener = urllib.request.build_opener(
            PublicOnlyHTTPHandler(), PublicOnlyHTTPSHandler(), SafeRedirectHandler()
        )
    return opener.open(request, timeout=timeout)


def check_public_url(url):
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ALLOWED_SCHEMES or not host:
        raise RemoteFetchBlocked(f"{url} is not an http(s) URL")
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
        # Behind a proxy, names are resolved by the proxy: a literal address never
        # reaches this branch, as resolving it can not fail
        if is_proxied(parts.scheme, host):
            return
        raise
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
