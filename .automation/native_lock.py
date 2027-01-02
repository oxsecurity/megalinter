#!/usr/bin/env python3
# Generates megalinter/descriptors/native-locks/** from the `native_install` descriptor properties
# and the `provision` blocks of native-runtimes.yml.
#
# Every artifact is downloaded, verified with the strongest mechanism declared in its `provenance`
# (GitHub attestation, cosign, GPG, upstream checksums file), then pinned by sha256 in the lock.
# A version already locked whose artifact changed upstream is a hard failure (re-tagged release).
#
# The versions pinned in the descriptors already waited for the release cooldown of renovate.json5
# (security updates skip it). The dependencies they pull (npm, pip, gem) wait for it here: a version
# younger than the cooldown is not chosen, and a lock that can not do without it fails.
# --accept-recent accepts the younger versions of a package, for a security fix.
#
# --check compares the locks with the descriptors, without network (native_lock_content.py).
# native_lock_verify.py compares the locks changed by a pull request with their upstream.
import argparse
import base64
import codecs
import datetime
import fnmatch
import gzip
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import partial

REPO_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_HOME)
sys.path.insert(0, os.path.join(REPO_HOME, ".automation"))

from megalinter.native import download as native_download  # noqa: E402
from megalinter.native import lock as native_lock  # noqa: E402
from megalinter.native.catalog import load_native_specs  # noqa: E402
from megalinter.native.context import NativeError  # noqa: E402
from megalinter.native.download import build_opener, check_https  # noqa: E402
from megalinter.native.resolve import (  # noqa: E402
    platform_native_install,
    render_asset_template,
    resolve_native_install,
)
from megalinter.native.runtimes import load_runtime_catalog  # noqa: E402
from native_lock_content import (  # noqa: E402
    BUILD_ATTESTATION,
    NUGET_VERIFICATION,
    POWERSHELL_VERIFICATION,
    RELEASE_ATTESTATION,
    RELEASE_TAG_REGEX,
    asset_for_platform,
    binary_asset_fields,
    gemfile_content,
    linter_lock_problem,
    lock_files,
    normalized_name,
    npm_package_json,
    nuget_fields,
    powershell_module_fields,
    provenance_identity,
    read_lock_file,
    runtime_lock_problem,
    runtime_provision_resolved,
)
from renovate_release_cooldown import read_cooldown  # noqa: E402

KEYS_DIR = os.path.join(REPO_HOME, ".automation", "native-keys")
DOWNLOAD_WORKERS = 6
# Bump the version of a method when its lock content changes: existing locks are regenerated
GENERATOR_VERSIONS = {"npm": 2, "gem": 2}
# A frozen bundle only installs on a platform listed in Gemfile.lock: list every native one, Windows included
GEM_PLATFORMS = [
    "x86_64-linux",
    "aarch64-linux",
    "x86_64-darwin",
    "arm64-darwin",
    "x64-mingw-ucrt",
]
COMMAND_TIMEOUT_SECONDS = 1800
NPM_SIGNATURES_TIMEOUT_SECONDS = 900
# gh and cosign share a sigstore TUF cache that does not support concurrent refreshes
SIGSTORE_LOCK = threading.Lock()


def run(command, cwd=None, timeout=COMMAND_TIMEOUT_SECONDS):
    process = subprocess.run(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )
    output = process.stdout.decode("utf-8", errors="replace")
    if process.returncode != 0:
        raise NativeError(
            f"{' '.join(command)} failed ({process.returncode}):\n{output}"
        )
    return output


class CooldownError(NativeError):
    def __init__(self, packages, details):
        self.packages = packages
        super().__init__(
            f"{', '.join(packages)}: no version old enough for the release cooldown "
            f"satisfies the required versions\n{details}"
        )


# How npm and uv report a package whose versions are all younger than the cooldown
COOLDOWN_BLOCKED_REGEXES = [
    re.compile(r"No matching version found for (@?[^@\s]+)@.* with a date before"),
    re.compile(r"No versions available for (\S+)"),
    re.compile(r"`([^`]+)` was filtered by `exclude-newer`"),
]


def run_resolution(command, cwd=None):
    try:
        return run(command, cwd=cwd)
    except NativeError as e:
        packages = [
            package
            for regex in COOLDOWN_BLOCKED_REGEXES
            for package in regex.findall(str(e))
        ]
        if not packages:
            raise
        raise CooldownError(list(dict.fromkeys(packages)), str(e)) from e


def format_cutoff(options):
    return options.cooldown_cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")


def require_tool(name):
    found = shutil.which(name)
    if found is None:
        raise NativeError(f"{name} is required to generate native locks")
    return found


def with_retries(action):
    for attempt in range(1, native_download.ATTEMPTS + 1):
        try:
            return action()
        except (OSError, http.client.HTTPException) as e:
            if (
                not native_download.is_transient_error(e)
                or attempt == native_download.ATTEMPTS
            ):
                raise
            time.sleep(native_download.retry_delay(e, attempt))


def download(url, folder, name=None):
    return with_retries(lambda: download_once(url, folder, name))


def download_once(url, folder, name):
    check_https(url)
    target = os.path.join(folder, name or os.path.basename(url.split("?")[0]) or "file")
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(
        url, headers={"User-Agent": "megalinter-native-lock"}
    )
    with (
        build_opener().open(request, timeout=120) as response,
        open(target, "wb") as out,
    ):
        for chunk in iter(lambda: response.read(1 << 18), b""):
            digest.update(chunk)
            size += len(chunk)
            out.write(chunk)
        # Reading by chunks does not report a connection closed before the end of the file: a
        # partial file would be locked, or called altered
        expected = response.headers.get("Content-Length")
    if expected is not None and size != int(expected):
        raise http.client.IncompleteRead(b"", int(expected) - size)
    return target, digest.hexdigest(), size


BARE_HASH_KEY = ""
HEX_DIGEST_REGEX = re.compile(r"^[0-9a-fA-F]{64,128}$")


def parse_checksums(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    entries = {}
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            entries[os.path.basename(parts[1].lstrip("*"))] = parts[0].lower()
        elif len(parts) == 1 and HEX_DIGEST_REGEX.match(parts[0]):
            entries[BARE_HASH_KEY] = parts[0].lower()
    return entries


def file_digest(path, algorithm):
    digest = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 18), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_cosign(provenance, version, target_file, folder, asset_name):
    cosign = require_tool("cosign")
    cosign_info = provenance["cosign"]
    identity = provenance_identity(cosign_info, version)
    command = [
        cosign,
        "verify-blob",
        (
            "--certificate-identity"
            if cosign_info.get("identity")
            else "--certificate-identity-regexp"
        ),
        identity,
    ]
    command += ["--certificate-oidc-issuer", cosign_info["issuer"]]
    for key, option, file_name in (
        ("bundle_url", "--bundle", "cosign.sigstore.json"),
        ("signature_url", "--signature", "cosign.sig"),
        ("certificate_url", "--certificate", "cosign.pem"),
    ):
        if cosign_info.get(key):
            downloaded, _, _ = download(
                render_asset_template(cosign_info[key], version, asset_name),
                folder,
                file_name,
            )
            command += [option, downloaded]
    run_sigstore([*command, target_file])
    return "cosign:" + identity


def verify_gpg(provenance, version, target_file, folder, asset_name):
    gpg = require_tool("gpg")
    gpg_info = provenance["gpg"]
    signature, _, _ = download(
        render_asset_template(gpg_info["signature_url"], version, asset_name),
        folder,
        "gpg.sig",
    )
    keyring = os.path.join(KEYS_DIR, gpg_info["keyring"])
    if not os.path.isfile(keyring):
        raise NativeError(f"GPG keyring not found: {keyring}")
    home = tempfile.mkdtemp(dir=folder)
    run([gpg, "--homedir", home, "--batch", "--import", keyring])
    run(
        [
            gpg,
            "--homedir",
            home,
            "--batch",
            "--trust-model",
            "always",
            "--verify",
            signature,
            target_file,
        ]
    )
    return "gpg:" + gpg_info["keyring"]


SIGSTORE_RETRIES = 3
SIGSTORE_RETRY_DELAY_SECONDS = 15
# gh, cosign, or the download of the sigstore trust root (TUF) on a cold cache
SIGSTORE_TRANSIENT_REGEX = re.compile(
    r"Sigstore verifier|HTTP (?:429|5\d\d)|timeout|TLS handshake"
    r"|connection (?:reset|refused)|unexpected EOF",
    re.IGNORECASE,
)


def run_sigstore(command):
    for attempt in range(1, SIGSTORE_RETRIES + 1):
        try:
            with SIGSTORE_LOCK:
                return run(command)
        except NativeError as e:
            if (
                not SIGSTORE_TRANSIENT_REGEX.search(str(e))
                or attempt == SIGSTORE_RETRIES
            ):
                raise
            time.sleep(SIGSTORE_RETRY_DELAY_SECONDS)


def has_build_attestation(repository, sha256):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/attestations/sha256:{sha256}"
        "?predicate_type=provenance",
        headers={"User-Agent": "megalinter-native-lock"},
    )
    if os.environ.get("GH_TOKEN"):
        # Not sent to the host of a redirection
        request.add_unredirected_header(
            "Authorization", f"Bearer {os.environ['GH_TOKEN']}"
        )
    try:
        return bool(json.loads(read_url(request))["attestations"])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


# Build provenance attestation (actions/attest-build-provenance), else attestation of an
# immutable GitHub release (gh release verify-asset): both are signed by GitHub. The second one
# only says that the file is the one of the release, not how it was built: it is used only when
# no build attestation exists, never when one exists and is refused
def verify_github_attestation(provenance, asset_file, asset_url, sha256):
    gh = require_tool("gh")
    repository = provenance["github_attestation"]
    command = [gh, "attestation", "verify", asset_file, "--repo", repository]
    if provenance.get("signer_workflow"):
        command += ["--signer-workflow", provenance["signer_workflow"]]
    try:
        run_sigstore(command)
        return f"{BUILD_ATTESTATION}:{repository}"
    except NativeError as build_error:
        tag = RELEASE_TAG_REGEX.search(asset_url)
        if tag is None or has_build_attestation(repository, sha256):
            raise
        try:
            run_sigstore(
                [
                    gh,
                    "release",
                    "verify-asset",
                    tag.group(1),
                    asset_file,
                    "--repo",
                    repository,
                ]
            )
        except NativeError as release_error:
            raise NativeError(f"{build_error}\n{release_error}") from release_error
        logging.warning(
            f"{asset_url}: no build attestation, only the release attestation is verified"
        )
        return f"{RELEASE_ATTESTATION}:{repository}@{tag.group(1)}"


def verify_asset(provenance, version, asset_file, asset_url, sha256, folder):
    verifications = []
    asset_name = os.path.basename(asset_url.split("?")[0])
    if provenance.get("unverified"):
        return ["unverified: " + provenance["unverified"]]
    checksums_file = None
    if provenance.get("checksums_url"):
        checksums_file, _, _ = download(
            render_asset_template(provenance["checksums_url"], version, asset_name),
            folder,
            "checksums.txt",
        )
        algorithm = (
            "sha512" if provenance.get("checksums_format") == "sha512sum" else "sha256"
        )
        entries = parse_checksums(checksums_file)
        expected = entries.get(asset_name) or entries.get(BARE_HASH_KEY)
        if expected is None:
            raise NativeError(
                f"{asset_name} not listed in {provenance['checksums_url']}"
            )
        if file_digest(asset_file, algorithm) != expected:
            raise NativeError(
                f"{asset_url}: checksum differs from the upstream checksums file"
            )
        verifications.append("checksums_url")
    if provenance.get("cosign"):
        verifications.append(
            verify_cosign(
                provenance, version, checksums_file or asset_file, folder, asset_name
            )
        )
    if provenance.get("gpg"):
        verifications.append(
            verify_gpg(
                provenance, version, checksums_file or asset_file, folder, asset_name
            )
        )
    if provenance.get("github_attestation"):
        verifications.append(
            verify_github_attestation(provenance, asset_file, asset_url, sha256)
        )
    if not verifications:
        raise NativeError("provenance declares no verification mechanism")
    return verifications


def lock_asset(asset, provenance, version, folder):
    fields = binary_asset_fields(asset, version)
    url = fields["url"]
    asset_folder = tempfile.mkdtemp(dir=folder)
    path, sha256, size = download(url, asset_folder)
    verification = verify_asset(provenance, version, path, url, sha256, asset_folder)
    return {**fields, "sha256": sha256, "size": size, "verification": verification}


def lock_binary(key, resolved, folder, previous, options):
    platforms = {}
    jobs = {}
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
        for platform in resolved.get("platforms", []):
            effective = platform_native_install(resolved, platform)
            asset = asset_for_platform(effective, platform)
            jobs[platform] = pool.submit(
                lock_asset, asset, effective["provenance"], effective["version"], folder
            )
        for platform, job in jobs.items():
            entry = job.result()
            platforms[platform] = {"version": resolved["version"], "assets": [entry]}
            check_previous_asset(key, previous, platform, entry, options)
            check_not_weaker(key, previous, platform, entry, options)
    return {"platforms": platforms}


# The previous lock can be an altered one, that is generated again: what is malformed is left out
def previous_assets(previous, platform):
    try:
        assets = previous["platforms"][platform]["assets"]
        return [asset for asset in assets if asset.keys() >= {"url", "sha256"}]
    except (AttributeError, KeyError, TypeError):
        return []


def check_previous_asset(key, previous, platform, entry, options):
    if options.accept_changes:
        return
    for old_asset in previous_assets(previous, platform):
        if old_asset["url"] == entry["url"] and old_asset["sha256"] != entry["sha256"]:
            raise NativeError(
                f"{key} {platform}: {entry['url']} changed upstream "
                f"({old_asset['sha256']} -> {entry['sha256']}). Review, then re-run with --accept-changes"
            )


def has_build_verification(verification):
    return any(item.startswith(BUILD_ATTESTATION + ":") for item in verification)


# The other kinds of verification are written in the descriptor: changing them is a visible choice.
# The release attestation replaces the one of the build without any change of the descriptor
def is_weaker(verification, old_verification):
    return has_build_verification(old_verification) and any(
        item.startswith(RELEASE_ATTESTATION + ":") for item in verification
    )


def check_not_weaker(key, previous, platform, entry, options):
    name = key.removeprefix("runtime ")
    if name in options.accept_weaker:
        return
    for old_asset in previous_assets(previous, platform):
        if is_weaker(entry["verification"], old_asset.get("verification") or []):
            raise NativeError(
                f"{key} {platform}: {entry['url']} has no build attestation anymore, its previous "
                "version had one: only the attestation of the release remains. Find out why, then "
                f"re-run with --accept-weaker {name}"
            )


# Platform-specific packages reachable only through optionalDependencies are optional for npm, but
# packages vendored with their own shrinkwrap (esbuild in @salesforce/plugin-code-analyzer) are
# locked without the flag, and npm ci then fails with EBADPLATFORM on the other platforms
def mark_platform_packages_optional(package_lock):
    packages = package_lock.get("packages", {})
    optional_names = set()
    required_names = set()
    for entry in packages.values():
        optional_names.update((entry.get("optionalDependencies") or {}).keys())
        required_names.update((entry.get("dependencies") or {}).keys())
    for path, entry in packages.items():
        name = path.rsplit("node_modules/", 1)[-1]
        if (
            path
            and (entry.get("os") or entry.get("cpu"))
            and name in optional_names
            and name not in required_names
        ):
            entry["optional"] = True
    return package_lock


# npm silently leaves out an optional dependency it finds no version for: a tool whose binaries
# are optional packages, released with it, would be locked without them
def check_npm_optional_packages(package_lock):
    packages = package_lock.get("packages", {})
    missing = set()
    for path, entry in packages.items():
        parents = [path]
        while parents[-1]:
            parents.append(parents[-1].rpartition("node_modules/")[0].rstrip("/"))
        for name in entry.get("optionalDependencies") or {}:
            if not any(
                f"{parent}/node_modules/{name}".lstrip("/") in packages
                for parent in parents
            ):
                missing.add(name)
    if missing:
        raise CooldownError(
            sorted(missing), "npm left these optional packages out of the lock"
        )


def lock_npm(key, resolved, folder, options):
    work = tempfile.mkdtemp(dir=folder)
    package_json = npm_package_json(key, resolved["packages"])
    with open(os.path.join(work, "package.json"), "w", encoding="utf-8") as f:
        json.dump(package_json, f)
    npm = require_tool("npm")
    command = [
        npm,
        "install",
        "--package-lock-only",
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        "--before",
        format_cutoff(options),
    ]
    # Exclusions need npm 11.17: an older version applies the cooldown to these packages too
    for name in [*package_json["dependencies"], *options.accept_recent]:
        command += ["--min-release-age-exclude", name]
    run_resolution(command, cwd=work)
    if options.verify_signatures:
        run(
            [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
            cwd=work,
            timeout=NPM_SIGNATURES_TIMEOUT_SECONDS,
        )
        run(
            [npm, "audit", "signatures"],
            cwd=work,
            timeout=NPM_SIGNATURES_TIMEOUT_SECONDS,
        )
    with open(os.path.join(work, "package-lock.json"), "r", encoding="utf-8") as f:
        package_lock = mark_platform_packages_optional(json.load(f))
    check_npm_optional_packages(package_lock)
    return {"common": {"package_json": package_json, "package_lock": package_lock}}


PIP_NAME_REGEX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def lock_pip(key, resolved, folder, options):
    work = tempfile.mkdtemp(dir=folder)
    requirements_in = os.path.join(work, "requirements.in")
    with open(requirements_in, "w", encoding="utf-8") as f:
        f.write("\n".join(resolved["packages"]) + "\n")
    command = [
        require_tool("uv"),
        "pip",
        "compile",
        "--universal",
        "--generate-hashes",
        "--no-header",
        "--no-annotate",
        "--no-config",
        requirements_in,
        "-o",
        os.path.join(work, "requirements.txt"),
        "--exclude-newer",
        format_cutoff(options),
    ]
    pinned = map(native_lock.PINNED_PIP_PACKAGE_REGEX.match, resolved["packages"])
    exempted = [match.group(1) for match in pinned if match]
    exempted += filter(PIP_NAME_REGEX.match, options.accept_recent)
    for name in dict.fromkeys(exempted):
        command += ["--exclude-newer-package", f"{name}=false"]
    declared_floor = native_lock.python_version_floor(resolved)
    floor = native_lock.pip_python_floor(resolved, read_json_url)
    if resolved.get("allow_source_build") is None:
        command += ["--only-binary", ":all:"]
    if floor:
        command += ["--python-version", floor]
    run_resolution(command)
    with open(os.path.join(work, "requirements.txt"), "r", encoding="utf-8") as f:
        common = {"requirements": f.read()}
    if floor != declared_floor:
        logging.warning(
            f"{key}: Python floor raised from {declared_floor} to {floor} "
            "(Requires-Python of the pinned packages): update its native_install requires"
        )
        common["python_requires"] = f">={floor}"
    return {"common": common}


GEM_LOCKED_REGEX = re.compile(r"^ {4}(\S+) \(([^)-]+)", re.MULTILINE)
GEM_EXCLUSION_REGEX = re.compile(r"^ {2}\S+ \(!= .*\)\n", re.MULTILINE)
GEM_INFO_VERSION_REGEX = re.compile(r"^(\d[^\s-]*)\S* ")
GEM_CREATED_AT_REGEX = re.compile(r"\bcreated_at:([^\s,]+)")


def locked_gem_versions(gemfile_lock):
    versions = {}
    for name, version in GEM_LOCKED_REGEX.findall(gemfile_lock):
        versions.setdefault(name, set()).add(version)
    return versions


# A version counts once per platform in the index: all its files must be old enough. A version
# without date is refused, so that a change of the index does not silently disable the cooldown
def recent_gem_versions(name, options):
    info = read_url(f"https://rubygems.org/info/{name}").decode("utf-8")
    recent = []
    for line in info.splitlines():
        version = GEM_INFO_VERSION_REGEX.match(line)
        date = GEM_CREATED_AT_REGEX.search(line)
        if version and (
            date is None
            or datetime.datetime.fromisoformat(date.group(1)) > options.cooldown_cutoff
        ):
            recent.append(version.group(1))
    return list(dict.fromkeys(recent))


# The cooldown option of `bundle lock` needs Bundler 4.0.18 (the version used here goes in the lock:
# the users would have to install it), and can not exempt the gems pinned in the descriptor.
# The dates it reads in the rubygems.org index are used to exclude the recent versions of the
# indirect gems, with requirements that only exist during the resolution
def lock_gem(key, resolved, folder, options):
    work = tempfile.mkdtemp(dir=folder)
    gemfile_path = os.path.join(work, "Gemfile")
    lock_path = os.path.join(work, "Gemfile.lock")
    gemfile = gemfile_content(resolved["packages"])
    exempted = set(options.accept_recent)
    for package in resolved["packages"]:
        name, _, version = package.partition(":")
        if version:
            exempted.add(name)
    bundle = require_tool("bundle")
    command = [bundle, "lock", "--add-checksums", "--add-platform", *GEM_PLATFORMS]

    recent = {name: [] for name in exempted}
    excluded = {}
    while True:
        requirements = "".join(
            f'gem "{name}", '
            + ", ".join(f'"!= {version}"' for version in versions)
            + "\n"
            for name, versions in excluded.items()
        )
        with open(gemfile_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(gemfile + requirements)
        try:
            run(command, cwd=work)
        except NativeError as e:
            blocked = [name for name in excluded if name in str(e)]
            if not blocked:
                raise
            raise CooldownError(blocked, str(e)) from e
        with open(lock_path, "r", encoding="utf-8") as f:
            gemfile_lock = f.read()
        locked = locked_gem_versions(gemfile_lock)
        for name in locked.keys() - recent.keys():
            recent[name] = recent_gem_versions(name, options)
        refused = [name for name in locked if locked[name] & set(recent[name])]
        if not refused:
            break
        excluded.update({name: recent[name] for name in refused})
        os.remove(lock_path)
    # The exclusions are requirements of the DEPENDENCIES section: without them, this is the lock
    # of the real Gemfile
    gemfile_lock = GEM_EXCLUSION_REGEX.sub("", gemfile_lock)
    return {"common": {"gemfile": gemfile, "gemfile_lock": gemfile_lock}}


GZIP_MAGIC = bytes([0x1F, 0x8B])


def read_url(url):
    return with_retries(lambda: read_url_once(url))


def read_url_once(url):
    with build_opener().open(url, timeout=60) as response:
        return response.read()


def read_json_url(url):
    content = read_url(url)
    # NuGet registration endpoints answer gzip-compressed documents
    if content[:2] == GZIP_MAGIC:
        content = gzip.decompress(content)
    return json.loads(content)


def nuget_package_hash(package, version):
    leaf = read_json_url(
        f"https://api.nuget.org/v3/registration5-gz-semver2/{package.lower()}/{version.lower()}.json"
    )
    return read_json_url(leaf["catalogEntry"])["packageHash"]


# One package for every platform
def same_entry_for_platforms(key, resolved, entry, previous, options):
    platforms = resolved.get("platforms", [])
    for platform in platforms:
        for asset in entry["assets"]:
            check_previous_asset(key, previous, platform, asset, options)
    return {"platforms": {platform: entry for platform in platforms}}


def lock_dotnet_tool(key, resolved, folder, previous, options):
    package = resolved["packages"][0]
    version = resolved["version"]
    fields = nuget_fields(package, version)
    path, sha256, size = download(fields["url"], tempfile.mkdtemp(dir=folder))
    registry_hash = base64.b64decode(nuget_package_hash(package, version)).hex()
    if file_digest(path, "sha512") != registry_hash:
        raise NativeError(
            f"{package} {version}: nupkg differs from the NuGet registry hash"
        )
    asset = {
        **fields,
        "sha256": sha256,
        "size": size,
        "verification": NUGET_VERIFICATION,
    }
    entry = {"package": package, "version": version, "assets": [asset]}
    return same_entry_for_platforms(key, resolved, entry, previous, options)


def lock_go(key, resolved, folder):
    go = require_tool("go")
    sums = {}
    env = {
        **os.environ,
        "GOFLAGS": "-mod=mod",
        "GOTOOLCHAIN": "local",
        "GONOSUMDB": "",
        "GOSUMDB": "sum.golang.org",
    }
    for package in resolved["packages"]:
        module = package.split("@")[0]
        version = package.split("@")[1]
        process = subprocess.run(
            [go, "mod", "download", "-json", f"{module}@{version}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            check=False,
            cwd=tempfile.mkdtemp(dir=folder),
        )
        if process.returncode != 0:
            raise NativeError(process.stdout.decode("utf-8", errors="replace"))
        sums[package] = json.loads(process.stdout)["Sum"]
    return {"common": {"packages": resolved["packages"], "sums": sums}}


def lock_powershell_module(key, resolved, folder, previous, options):
    assets = []
    for package in resolved["packages"]:
        fields = powershell_module_fields(package, resolved.get("version"))
        _, sha256, size = download(
            fields["url"],
            tempfile.mkdtemp(dir=folder),
            f"{fields['module']}.{fields['module_version']}.nupkg",
        )
        assets.append(
            {
                **fields,
                "sha256": sha256,
                "size": size,
                "verification": POWERSHELL_VERIFICATION,
            }
        )
    return same_entry_for_platforms(
        key, resolved, {"assets": assets}, previous, options
    )


LOCKERS = {
    "binary": lock_binary,
    "dotnet_tool": lock_dotnet_tool,
    "powershell_module": lock_powershell_module,
    "npm": lambda key, resolved, folder, previous, options: lock_npm(
        key, resolved, folder, options
    ),
    "pip": lambda key, resolved, folder, previous, options: lock_pip(
        key, resolved, folder, options
    ),
    "gem": lambda key, resolved, folder, previous, options: lock_gem(
        key, resolved, folder, options
    ),
    "go": lambda key, resolved, folder, previous, options: lock_go(
        key, resolved, folder
    ),
    "runtime_provided": lambda key, resolved, folder, previous, options: {},
}


def read_previous(key):
    try:
        return native_lock.load_lock(key)
    except NativeError:
        return None
    except (AttributeError, ValueError) as e:
        logging.warning(f"{key}: regenerating a malformed lock: {e}")
        return None


def read_previous_runtime(name, path):
    try:
        return read_lock_file(path)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        logging.warning(f"runtime {name}: regenerating a malformed lock: {e}")
        return {}


PIP_LOCKED_NAME_REGEX = re.compile(r"^([^\s=\[]+)[^\s=]*==", re.MULTILINE)


def locked_package_names(lock):
    common = lock.get("common") or {}
    npm_packages = (common.get("package_lock") or {}).get("packages") or {}
    return {
        *(path.rpartition("node_modules/")[2] for path in npm_packages),
        *PIP_LOCKED_NAME_REGEX.findall(common.get("requirements") or ""),
        *locked_gem_versions(common.get("gemfile_lock") or ""),
    }


# A security fix of an indirect dependency does not change the descriptor: accepting its recent
# versions is what asks for the new lock
def contains_accepted_package(lock, options):
    names = list(map(normalized_name, locked_package_names(lock)))
    return any(
        fnmatch.filter(names, normalized_name(pattern))
        for pattern in options.accept_recent
    )


def lock_linter(spec, options, folder):
    if spec.linter.get("disabled") is True:
        return "skipped (disabled linter)"
    resolved = resolve_native_install(spec)
    previous = read_previous(spec.key)
    spec_hash = native_lock.compute_spec_hash(resolved)
    generator = GENERATOR_VERSIONS.get(resolved["method"], 1)
    if (
        previous
        and previous.get("spec_hash") == spec_hash
        and previous.get("generator", 1) >= generator
        and not options.force
        and not contains_accepted_package(previous, options)
    ):
        problem = linter_lock_problem(spec.key, resolved, generator, previous)
        if problem is None:
            return "unchanged"
        logging.warning(f"{spec.key}: regenerating an altered lock: {problem}")
    method = resolved["method"]
    if method not in LOCKERS:
        raise NativeError(f"{spec.key}: no lock generator for method {method}")
    content = LOCKERS[method](spec.key, resolved, folder, previous, options)
    lock = {
        "linter": spec.key,
        "method": method,
        "spec_hash": spec_hash,
        "generator": generator,
        **content,
    }
    problem = linter_lock_problem(spec.key, resolved, generator, with_lock_header(lock))
    if problem:
        raise NativeError(f"{spec.key}: the generated lock is refused: {problem}")
    native_lock.write_lock(spec.key, lock)
    return "locked"


def with_lock_header(lock):
    return {
        "@generated": native_lock.LOCK_HEADER,
        "format": native_lock.LOCK_FORMAT_VERSION,
        **lock,
    }


def lock_runtime(name, definition, options, folder):
    provision = definition.get("provision") or {}
    if not provision.get("assets"):
        return "skipped"
    resolved = runtime_provision_resolved(definition)
    path = native_lock.runtime_lock_path(name)
    spec_hash = native_lock.compute_spec_hash(resolved)
    previous = read_previous_runtime(name, path)
    problem = None
    if previous.get("spec_hash") == spec_hash:
        problem = runtime_lock_problem(name, resolved, previous)
        if problem:
            logging.warning(f"runtime {name}: regenerating an altered lock: {problem}")
        elif not options.force:
            return "unchanged"
    try:
        content = lock_binary("runtime " + name, resolved, folder, previous, options)
    except urllib.error.HTTPError as e:
        if e.code != 404 or not provision.get("archives_url"):
            raise
        if problem:
            raise NativeError(
                f"the lock is altered ({problem}), and can not be generated again: this version of "
                f"{name} is superseded upstream. Restore the lock from the git history, or update "
                "the version"
            ) from e
        check_archived_runtime(
            name, provision["archives_url"], previous, spec_hash, folder
        )
        return "unchanged (superseded upstream, verified in the archives)"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(
            with_lock_header({"runtime": name, "spec_hash": spec_hash, **content}),
            f,
            indent=2,
            sort_keys=True,
        )
        f.write("\n")
    return "locked"


# The vendor moves a superseded build to its archives, and removes it from its checksums file: the
# archived file is compared with the sha256 locked when the provenance could still be verified
def check_archived_runtime(name, archives_url, previous, spec_hash, folder):
    if previous.get("spec_hash") != spec_hash:
        raise NativeError(
            f"this version of {name} is superseded upstream: its provenance can not be verified "
            "anymore, and no previous lock contains its sha256"
        )
    for entry in previous["platforms"].values():
        for asset in entry["assets"]:
            url = render_asset_template(
                archives_url, entry["version"], os.path.basename(asset["url"])
            )
            _, sha256, _ = download(url, tempfile.mkdtemp(dir=folder))
            if sha256 != asset["sha256"]:
                raise NativeError(
                    f"{url} differs from the locked build ({asset['sha256']} -> {sha256})"
                )


class LockCheck:
    def __init__(self):
        # Without lock, or whose lock is the one of another version of the descriptor
        self.stale = []
        # Lock up to date with its descriptor, with another content than the generated one
        self.invalid = {}
        # Files of a removed or renamed linter: the generator does not delete them
        self.unknown = []

    def add(self, name, path, resolved, find_lock_problem):
        try:
            lock = read_lock_file(path)
        except FileNotFoundError:
            self.stale.append(name)
            return
        except ValueError as e:
            self.invalid[name] = f"malformed lock ({e})"
            return
        if lock.get("spec_hash") != native_lock.compute_spec_hash(resolved):
            self.stale.append(name)
            return
        problem = find_lock_problem(lock)
        if problem:
            self.invalid[name] = problem


def check_locks(specs):
    check = LockCheck()
    for spec in specs:
        if spec.linter.get("disabled") is True:
            continue
        resolved = resolve_native_install(spec)
        generator = GENERATOR_VERSIONS.get(resolved["method"], 1)
        check.add(
            spec.key,
            native_lock.lock_path(spec.key),
            resolved,
            partial(linter_lock_problem, spec.key, resolved, generator),
        )
    return check


def runtimes_to_lock():
    return {
        name: runtime_provision_resolved(definition)
        for name, definition in load_runtime_catalog().items()
        if (definition.get("provision") or {}).get("assets")
    }


def check_runtime_locks(check):
    for name, resolved in runtimes_to_lock().items():
        check.add(
            f"runtime {name}",
            native_lock.runtime_lock_path(name),
            resolved,
            partial(runtime_lock_problem, name, resolved),
        )


# A file that no linter uses yet would be used by the one that later takes its name
def check_unknown_lock_files(specs, check):
    known = {f"{spec.key}.json" for spec in specs}
    known |= {f"runtimes/{name}.json" for name in runtimes_to_lock()}
    for file in sorted(lock_files(native_lock.locks_dir()) - known):
        check.unknown.append(file)


# Another code than the one of a crash: pull requests only get a warning for a stale lock
STALE_EXIT_CODE = 3


def run_check(specs, all_locks):
    check = check_locks(specs)
    # The runtime locks ship in the PyPI package too: check them unless linters were selected
    if all_locks:
        check_runtime_locks(check)
        check_unknown_lock_files(specs, check)
    for key in check.stale:
        logging.error(f"{key}: native lock missing or stale")
    for key, problem in check.invalid.items():
        logging.error(
            f"{key}: native lock altered: {problem}. Locks are never edited by hand: run the "
            '"Native locks" workflow, or python .automation/native_lock.py --runtimes'
        )
    for file in check.unknown:
        logging.error(
            f"{file}: native lock altered: no linter nor runtime of the descriptors uses this lock. "
            "Delete this file, or add the missing linter to the descriptors"
        )
    if check.invalid or check.unknown:
        return 1
    return STALE_EXIT_CODE if check.stale else 0


def split_names(value):
    return re.findall(r"[^\s,]+", value)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate native install locks")
    parser.add_argument(
        "only", nargs="*", help="Linter keys or descriptor ids (default: all)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only report the missing or stale locks (exit code 3), and the ones whose content is "
        "not the one of the descriptors (exit code 1)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate even when the descriptor did not change",
    )
    parser.add_argument(
        "--accept-changes",
        action="store_true",
        help="Accept upstream changes of an already locked version",
    )
    parser.add_argument(
        "--accept-weaker",
        metavar="LINTERS",
        type=split_names,
        default=[],
        help="Accept that the new version of these linters or runtimes has no build attestation "
        "anymore. Names separated by commas or spaces",
    )
    parser.add_argument(
        "--accept-recent",
        metavar="PACKAGES",
        type=split_names,
        default=[],
        help="Accept the versions of these packages younger than the release cooldown (security "
        "fix), and regenerate the locks that contain them. Names separated by commas or spaces, "
        "npm packages can be patterns (@scope/*)",
    )
    parser.add_argument(
        "--verify-signatures",
        action="store_true",
        help="Run npm audit signatures on npm locks",
    )
    parser.add_argument(
        "--runtimes",
        action="store_true",
        help="Also lock the runtimes of native-runtimes.yml",
    )
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    specs = load_native_specs(only=set(options.only) or None)
    if options.check:
        return run_check(specs, all_locks=not options.only)
    options.cooldown_cutoff = datetime.datetime.now(datetime.UTC) - read_cooldown()
    failures = []
    folder = tempfile.mkdtemp(prefix="native-lock-")
    try:
        for spec in specs:
            try:
                logging.info(f"{spec.key}: {lock_linter(spec, options, folder)}")
            except (
                Exception
            ) as e:  # noqa: BLE001 - report every failing lock and continue
                logging.error(f"{spec.key}: FAILED: {e}")
                failures.append((spec.key, str(e), linter_failure_action(spec.key, e)))
        if options.runtimes:
            for name, definition in load_runtime_catalog().items():
                try:
                    logging.info(
                        f"runtime {name}: {lock_runtime(name, definition, options, folder)}"
                    )
                except (
                    Exception
                ) as e:  # noqa: BLE001 - report every failing lock and continue
                    logging.error(f"runtime {name}: FAILED: {e}")
                    failures.append(
                        (
                            f"runtime {name}",
                            str(e),
                            f"update the {name} runtime in native-runtimes.yml, "
                            "then run: python .automation/native_lock.py --runtimes",
                        )
                    )
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    report_failures(failures)
    return 1 if failures else 0


def linter_failure_action(key, error):
    command = f"python .automation/native_lock.py {key}"
    if isinstance(error, CooldownError):
        packages = ",".join(error.packages)
        return (
            "wait until the end of the release cooldown. For a security fix, accept these packages "
            f'with the accept_recent input of the "Native locks" workflow ({packages}), '
            f'or run: {command} --accept-recent "{packages}"'
        )
    return f"update the native_install of {key} in its descriptor, then run: {command}"


# The failures are printed again at the end, as the last lines of the log: among the
# "unchanged" lines of 140 linters they were hard to find
def report_failures(failures):
    if not failures:
        return
    lines = [
        "",
        "=" * 80,
        f"{len(failures)} native lock(s) could not be generated: "
        + ", ".join(name for name, _, _ in failures),
        "Their previous locks are kept. The other locks were generated.",
        "=" * 80,
    ]
    for name, error, action in failures:
        lines += ["", f"--- {name} ---", error.strip(), f"How to fix: {action}"]
    logging.error("\n".join(lines))
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    # Annotations show on the run page, without opening the log
    for name, error, action in failures:
        title = annotation_escape(f"Native lock failed: {name}", is_property=True)
        message = annotation_escape(f"{error.strip()}\n\nHow to fix: {action}")
        sys.stdout.write(f"::error title={title}::{message}\n")
    sys.stdout.flush()
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(f"## {len(failures)} native lock(s) failed\n\n")
            for name, error, action in failures:
                f.write(f"### {name}\n\n```text\n{error.strip()}\n```\n\n")
                f.write(f"How to fix: {action}\n\n")


def annotation_escape(text, is_property=False):
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if is_property:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


if __name__ == "__main__":
    sys.exit(main())
