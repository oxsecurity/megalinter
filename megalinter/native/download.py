import hashlib
import http.client
import logging
import os
import ssl
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from megalinter.native.context import NativeError

CHUNK_SIZE = 256 * 1024
USER_AGENT = "megalinter-native-installer"
TIMEOUT_SECONDS = 60
ATTEMPTS = 4
MAX_DELAY_SECONDS = 60


# Hosts that did not answer after all the attempts: their next files are tried only once
unreachable_hosts: set[str] = set()


class DownloadError(NativeError):
    pass


class TruncatedDownloadError(DownloadError):
    pass


class HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlparse(newurl).scheme != "https":
            raise NativeError(f"Refusing redirect to a non-HTTPS URL: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener():
    context = ssl.create_default_context()
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context), HttpsOnlyRedirectHandler()
    )


def sha256_of_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_https(url):
    if urlparse(url).scheme != "https":
        raise NativeError(f"Refusing to download from a non-HTTPS URL: {url}")


# fallback_url: where the vendor moves the file once a newer version is released. It is only
# tried when url answers 404, and its content must match the same sha256
def fetch_verified(
    url, sha256, size, cache_folder, offline=False, opener=None, fallback_url=None
):
    check_https(url)
    sha256 = sha256.lower()
    os.makedirs(cache_folder, exist_ok=True)
    cached = os.path.join(cache_folder, sha256)
    if os.path.isfile(cached) and sha256_of_file(cached) == sha256:
        logging.debug(f"[native] cache hit {url}")
        return cached
    if offline:
        raise NativeError(
            f"NATIVE_OFFLINE is true and {url} is not in the cache. "
            "Run once with NATIVE_OFFLINE=false to download it."
        )
    opener = opener or build_opener()
    try:
        try:
            download_with_retry(url, sha256, size, cache_folder, cached, opener)
        except urllib.error.HTTPError as e:
            if e.code != 404 or fallback_url is None:
                raise
            logging.info(f"[native] {url} not found, trying {fallback_url}")
            check_https(fallback_url)
            url = fallback_url
            download_with_retry(url, sha256, size, cache_folder, cached, opener)
    # The other linters are still installed after a NativeError
    except (OSError, http.client.HTTPException) as e:
        raise DownloadError(f"Unable to download {url}: {e}") from e
    return cached


# Many files are downloaded in a row: servers limit the rate, or are unavailable for a moment
def download_with_retry(url, sha256, size, cache_folder, target, opener):
    host = urlparse(url).netloc
    attempts = 1 if host in unreachable_hosts else ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            download_verified(url, sha256, size, cache_folder, target, opener)
            unreachable_hosts.discard(host)
            return
        except (OSError, http.client.HTTPException, TruncatedDownloadError) as e:
            if not is_transient_error(e):
                raise
            if attempt == attempts:
                if is_unreachable_error(e):
                    unreachable_hosts.add(host)
                else:
                    unreachable_hosts.discard(host)
                raise
            delay = retry_delay(e, attempt)
            logging.warning(
                f"[native] Download of {url} failed ({e}): "
                f"attempt {attempt + 1}/{attempts} in {delay} s"
            )
            time.sleep(delay)


def is_unreachable_error(error):
    return isinstance(error, (urllib.error.URLError, TimeoutError)) and not isinstance(
        error, urllib.error.HTTPError
    )


def is_transient_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (408, 429) or error.code >= 500
    # An untrusted certificate does not change, unlike the other network errors
    reason = getattr(error, "reason", error)
    if isinstance(reason, ssl.SSLCertVerificationError):
        return False
    # The other system errors come from this computer: disk full, folder not writable...
    return isinstance(
        error,
        (
            urllib.error.URLError,
            http.client.HTTPException,
            TruncatedDownloadError,
            ConnectionError,
            TimeoutError,
            ssl.SSLError,
        ),
    )


def retry_delay(error, attempt):
    headers = getattr(error, "headers", None)
    asked = str(headers.get("Retry-After", "")) if headers else ""
    delay = 2**attempt
    # Some servers answer 0: the attempts would follow each other without any delay
    if asked.isdecimal():
        delay = max(delay, int(asked))
    return min(delay, MAX_DELAY_SECONDS)


def download_verified(url, sha256, size, cache_folder, target, opener):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    received = 0
    handle, temp_path = tempfile.mkstemp(dir=cache_folder, suffix=".part")
    try:
        with (
            os.fdopen(handle, "wb") as out,
            opener.open(request, timeout=TIMEOUT_SECONDS) as response,
        ):
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                received += len(chunk)
                if size is not None and received > size:
                    raise NativeError(
                        f"{url} is larger than the {size} bytes recorded in the lock"
                    )
                digest.update(chunk)
                out.write(chunk)
        if size is not None and received != size:
            raise TruncatedDownloadError(
                f"{url} has {received} bytes, the lock records {size} bytes"
            )
        if digest.hexdigest() != sha256:
            raise NativeError(
                f"sha256 mismatch for {url}: expected {sha256}, got {digest.hexdigest()}"
            )
        os.replace(temp_path, target)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
