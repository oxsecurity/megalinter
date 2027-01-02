#!/usr/bin/env python3
# Compares the native locks changed by a pull request with their upstream (native-lock-verify.yml).
#
# The locks are not generated again to compare the results: the dependencies that npm, uv and
# bundler choose change every day, with the new releases and the release cooldown. Each entry
# that is not in the base branch is verified as it is: an asset is downloaded, hashed and checked
# with the provenance of its descriptor, a package is compared with the metadata of its registry,
# and must be required by another locked package. Nothing of what is downloaded is executed.
#
# Without --base-locks, everything is verified.
import argparse
import base64
import http.client
import json
import logging
import os
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import native_lock as generator  # noqa: E402
from megalinter.native import lock as native_lock  # noqa: E402
from megalinter.native.catalog import load_native_specs  # noqa: E402
from megalinter.native.context import NativeError  # noqa: E402
from megalinter.native.resolve import (  # noqa: E402
    platform_native_install,
    render_asset_template,
    resolve_native_install,
)
from megalinter.native.runtimes import load_runtime_catalog  # noqa: E402
from native_lock_content import (  # noqa: E402
    NPM_EDGE_FIELDS,
    NPM_REGISTRY,
    RUBYGEMS_REGISTRY,
    GemfileLock,
    asset_for_platform,
    declared_pip_names,
    normalized_name,
    npm_package_name,
    npm_parent_path,
    npm_shrinkwrap_owner,
    parse_requirements,
    reachable_names,
    read_lock_file,
    runtime_provision_resolved,
)

LOCK_WORKERS = 4
REGISTRY_WORKERS = 16
SUMMARY_NEW_PACKAGES = 50


class VerificationError(NativeError):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


# Several locks contain the same packages and assets: each one is read once
class Once:
    def __init__(self):
        self.guard = threading.Lock()
        self.locks = {}
        self.results = {}

    def get(self, key, action):
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            if key not in self.results:
                self.results[key] = action()
            return self.results[key]


class LockReport:
    def __init__(self, name):
        self.name = name
        self.changes = []
        self.warnings = []
        self.errors = []


class Verifier:
    def __init__(self, folder):
        self.folder = folder
        self.once = Once()
        self.registry_pool = ThreadPoolExecutor(max_workers=REGISTRY_WORKERS)

    def read_json(self, url):
        return self.once.get(url, lambda: generator.read_json_url(url))

    def work_folder(self):
        return tempfile.mkdtemp(dir=self.folder)

    # binary and runtimes

    def verify_assets(self, report, resolved, lock, base, archives_url=None):
        for platform, entry in lock["platforms"].items():
            old_assets = generator.previous_assets(base, platform)
            effective = platform_native_install(resolved, platform)
            for asset in entry["assets"]:
                if asset in old_assets:
                    continue
                self.verify_asset(report, platform, effective, asset, archives_url)
                self.compare_with_base(report, platform, asset, old_assets)

    def verify_asset(self, report, platform, effective, asset, archives_url):
        url = asset["url"]
        provenance = effective["provenance"]
        key = json.dumps([url, provenance], sort_keys=True)
        try:
            upstream = self.once.get(
                key,
                lambda: generator.lock_asset(
                    asset_for_platform(effective, platform),
                    provenance,
                    effective["version"],
                    self.folder,
                ),
            )
        except urllib.error.HTTPError as e:
            if e.code != 404 or not archives_url:
                raise
            # The vendor moved the build to its archives, without its checksums file
            archived = render_asset_template(
                archives_url, effective["version"], os.path.basename(url)
            )
            _, sha256, size = generator.download(archived, self.work_folder())
            upstream = {**asset, "sha256": sha256, "size": size}
            report.warnings.append(
                f"{platform}: {url} is superseded, only compared with {archived}"
            )
        for field in ("sha256", "size"):
            require(
                asset[field] == upstream[field],
                f"{platform}: the {field} of {url} is {upstream[field]}, not {asset[field]}",
            )
        require(
            not generator.is_weaker(upstream["verification"], asset["verification"]),
            f"{platform}: {url} has no build attestation, unlike what the lock says",
        )

    def compare_with_base(self, report, platform, asset, old_assets):
        for old_asset in old_assets:
            if old_asset["url"] == asset["url"]:
                if old_asset["sha256"] != asset["sha256"]:
                    report.warnings.append(
                        f"{platform}: {asset['url']} was published again with another content"
                    )
            if generator.is_weaker(asset["verification"], old_asset["verification"]):
                report.warnings.append(
                    f"{platform}: {asset['url']} has no build attestation anymore"
                )

    def verify_binary(self, report, key, resolved, lock, base):
        self.verify_assets(report, resolved, lock, base)

    # NuGet and PowerShell Gallery

    def verify_dotnet_tool(self, report, key, resolved, lock, base):
        self.verify_registry_assets(report, lock, base, self.check_nuget_hash)

    def verify_powershell_module(self, report, key, resolved, lock, base):
        self.verify_registry_assets(report, lock, base, lambda entry, path: None)

    def verify_registry_assets(self, report, lock, base, check_file):
        for platform, entry in lock["platforms"].items():
            old_assets = generator.previous_assets(base, platform)
            for asset in entry["assets"]:
                if asset in old_assets:
                    continue
                sha256, size = self.once.get(
                    asset["url"],
                    partial(self.download_registry_asset, entry, asset, check_file),
                )
                require(
                    (sha256, size) == (asset["sha256"], asset["size"]),
                    f"{platform}: {asset['url']} has the sha256 {sha256} ({size} bytes)",
                )
                self.compare_with_base(report, platform, asset, old_assets)

    def download_registry_asset(self, entry, asset, check_file):
        path, sha256, size = generator.download(asset["url"], self.work_folder())
        check_file(entry, path)
        os.remove(path)
        return sha256, size

    def check_nuget_hash(self, entry, path):
        expected = generator.nuget_package_hash(entry["package"], entry["version"])
        require(
            generator.file_digest(path, "sha512") == base64.b64decode(expected).hex(),
            f"{entry['package']} differs from the hash of the NuGet registry",
        )

    # npm

    def verify_npm(self, report, key, resolved, lock, base):
        packages = lock["common"]["package_lock"]["packages"]
        old_packages = ((base or {}).get("common") or {}).get("package_lock") or {}
        old_packages = old_packages.get("packages") or {}
        changed = {
            path: entry
            for path, entry in packages.items()
            if path and old_packages.get(path) != entry
        }
        compare_packages(report, npm_versions(old_packages), npm_versions(packages))
        downloaded = {
            path: entry for path, entry in changed.items() if "resolved" in entry
        }
        for _ in self.registry_pool.map(
            lambda item: self.verify_npm_package(*item), downloaded.items()
        ):
            pass
        for path, entry in changed.items():
            self.verify_vendored_npm_package(path, entry, packages)

    def verify_npm_package(self, path, entry):
        name = npm_package_name(path, entry)
        quoted = urllib.parse.quote(name, safe="@")
        manifest = self.read_json(f"{NPM_REGISTRY}{quoted}/{entry['version']}")
        distribution = manifest["dist"]
        require(
            entry["resolved"] == distribution["tarball"]
            and entry["integrity"] == distribution.get("integrity"),
            f"{path}: the npm registry has {distribution['tarball']} "
            f"{distribution.get('integrity')}",
        )
        check_npm_edges(path, entry, manifest)
        require(
            bool(entry.get("hasShrinkwrap")) == bool(manifest.get("_hasShrinkwrap")),
            f"{path}: hasShrinkwrap is not the one of the npm registry",
        )

    # Packages whose version is chosen by the publisher of another one: its shrinkwrap lists them,
    # or its archive contains them
    def verify_vendored_npm_package(self, path, entry, packages):
        owner = npm_shrinkwrap_owner(path, packages)
        if entry.get("inBundle"):
            owner = npm_bundle_owner(path, packages)
            require(owner, f"{path}: no package contains it")
        if owner is None:
            return
        shrinkwrap, bundled = self.npm_archive(packages[owner])
        relative_path = path.removeprefix(owner + "/")
        if entry.get("inBundle"):
            package = bundled.get(relative_path) or {}
            require(
                (package.get("name"), package.get("version"))
                == (npm_package_name(path, entry), entry["version"]),
                f"{path}: {owner} does not contain this version",
            )
            check_npm_edges(path, entry, package)
            return
        published = shrinkwrap.get(relative_path) or {}
        for field in ("version", "resolved", "integrity", *NPM_EDGE_FIELDS):
            require(
                published.get(field) == entry.get(field),
                f"{path}: {field} is not the one of the shrinkwrap of {owner}",
            )

    def npm_archive(self, entry):
        return self.once.get(entry["integrity"], lambda: self.read_npm_archive(entry))

    def read_npm_archive(self, entry):
        path, _, _ = generator.download(entry["resolved"], self.work_folder())
        algorithm, _, expected = entry["integrity"].partition("-")
        require(
            generator.file_digest(path, algorithm) == base64.b64decode(expected).hex(),
            f"{entry['resolved']} differs from its integrity",
        )
        shrinkwrap = {}
        bundled = {}
        # Read in memory, nothing is extracted
        with tarfile.open(path, "r|gz") as archive:
            for member in archive:
                name = member.name.partition("/")[2]
                if name == "npm-shrinkwrap.json":
                    shrinkwrap = json.load(archive.extractfile(member))["packages"]
                elif name.startswith("node_modules/") and name.endswith(
                    "/package.json"
                ):
                    self.read_bundled_package(
                        bundled, name.removesuffix("/package.json"), archive, member
                    )
        os.remove(path)
        return shrinkwrap, bundled

    def read_bundled_package(self, bundled, name, archive, member):
        try:
            package = json.load(archive.extractfile(member))
        except ValueError:
            # Test files of some packages: they are not in the lock
            return
        if isinstance(package, dict):
            bundled[name] = {
                field: package.get(field)
                for field in ("name", "version", *NPM_EDGE_FIELDS)
            }

    # pip

    def verify_pip(self, report, key, resolved, lock, base):
        common = lock["common"]
        old_common = (base or {}).get("common") or {}
        if common == old_common:
            return
        requirements = parse_requirements(common["requirements"])
        old_requirements = (
            parse_requirements(old_common["requirements"]) if old_common else []
        )
        compare_packages(
            report, pip_versions(old_requirements), pip_versions(requirements)
        )
        edges = {}
        metadata = self.registry_pool.map(self.pypi_metadata, requirements)
        for item, answer in zip(requirements, metadata, strict=True):
            published = {file["digests"]["sha256"] for file in answer["urls"]}
            unknown = set(item.hashes) - published
            require(
                not unknown,
                f"{item.name} {item.version}: PyPI has no file with the sha256 "
                f"{', '.join(sorted(unknown))}",
            )
            edges.setdefault(item.name, set()).update(
                pip_names(answer["info"].get("requires_dist"))
            )
        roots = declared_pip_names(resolved["packages"])
        if edges.keys() - reachable_names(roots, edges):
            self.add_wheel_dependencies(requirements, edges)
        unreachable = edges.keys() - reachable_names(roots, edges)
        require(not unreachable, f"no locked package requires {sorted(unreachable)}")
        floor = native_lock.pip_python_floor(resolved, self.read_json)
        raised = floor != native_lock.python_version_floor(resolved)
        require(
            common.get("python_requires") == (f">={floor}" if raised else None),
            f"python_requires must be the one of the pinned packages (>={floor})",
        )

    def pypi_metadata(self, item):
        return self.read_json(f"https://pypi.org/pypi/{item.name}/{item.version}/json")

    # PyPI gives no dependency for a version whose first uploaded file does not declare them
    def add_wheel_dependencies(self, requirements, edges):
        for item in requirements:
            answer = self.pypi_metadata(item)
            if answer["info"].get("requires_dist") is not None:
                continue
            for file in answer["urls"]:
                if file["packagetype"] == "bdist_wheel":
                    url = file["url"] + ".metadata"
                    text = self.once.get(url, partial(generator.read_url, url))
                    edges[item.name].update(
                        pip_names(
                            re.findall(
                                r"^Requires-Dist: (.+)$",
                                text.decode("utf-8", errors="replace"),
                                re.MULTILINE,
                            )
                        )
                    )
                    break

    # gem

    def verify_gem(self, report, key, resolved, lock, base):
        gems = GemfileLock(lock["common"]["gemfile_lock"])
        old_common = (base or {}).get("common") or {}
        old = GemfileLock(old_common["gemfile_lock"]) if old_common else None
        compare_packages(report, gem_versions(old) if old else {}, gem_versions(gems))
        if old is None or old.bundler_version != gems.bundler_version:
            require(
                gems.bundler_version in self.gem_index("bundler"),
                f"bundler {gems.bundler_version} is not on {RUBYGEMS_REGISTRY}",
            )
        changed = [
            spec
            for spec in gems.specs
            if old is None
            or old.specs.get(spec) != gems.specs[spec]
            or old.checksums.get(spec) != gems.checksums[spec]
        ]
        for name, version in changed:
            index = self.gem_index(name)
            require(version in index, f"{name} {version} is not on {RUBYGEMS_REGISTRY}")
            dependencies, sha256 = index[version]
            require(
                sha256 == gems.checksums[name, version],
                f"{name} {version} has the sha256 {sha256}",
            )
            invented = set(gems.specs[name, version]) - dependencies
            require(
                not invented, f"{name} {version} does not require {sorted(invented)}"
            )

    # Lines of the compact index: <version> <name>:<requirement>,...|checksum:<sha256>,...
    def gem_index(self, name):
        url = f"{RUBYGEMS_REGISTRY}/info/{name}"
        text = self.once.get(url, lambda: generator.read_url(url).decode("utf-8"))
        index = {}
        for line in text.splitlines():
            version, _, details = line.partition(" ")
            dependencies, _, properties = details.partition("|")
            checksum = re.search(r"\bchecksum:([0-9a-f]{64})", properties)
            names = {
                dependency.partition(":")[0]
                for dependency in dependencies.strip().split(",")
                if dependency
            }
            index[version] = (names, checksum and checksum.group(1))
        return index

    # Go

    def verify_go(self, report, key, resolved, lock, base):
        old_sums = ((base or {}).get("common") or {}).get("sums") or {}
        for package, checksum in lock["common"]["sums"].items():
            if old_sums.get(package) == checksum:
                continue
            module, _, version = package.partition("@")
            # Uppercase letters are escaped in the URLs of the Go module services
            path = re.sub("[A-Z]", lambda m: "!" + m.group(0).lower(), module)
            url = f"https://sum.golang.org/lookup/{path}@{version}"
            lines = self.once.get(url, partial(generator.read_url, url)).decode("utf-8")
            require(
                f"{module} {version} {checksum}" in lines.splitlines(),
                f"{package}: sum.golang.org has another checksum",
            )

    def verify_runtime_provided(self, report, key, resolved, lock, base):
        pass


# The other packages are locked because these fields require them
def check_npm_edges(path, entry, manifest):
    for field in NPM_EDGE_FIELDS:
        published = manifest.get(field) or {}
        for dependency, version_range in (entry.get(field) or {}).items():
            require(
                published.get(dependency) == version_range,
                f"{path}: {npm_package_name(path, entry)} {entry['version']} does not require "
                f"{dependency} {version_range}",
            )


# Closest downloaded package above a bundled one
def npm_bundle_owner(path, packages):
    while path := npm_parent_path(path):
        if "resolved" in packages.get(path, {}):
            return path
    return None


def npm_versions(packages):
    versions = {}
    for path, entry in packages.items():
        if path:
            versions.setdefault(npm_package_name(path, entry), set()).add(
                entry["version"]
            )
    return versions


def pip_versions(requirements):
    versions = {}
    for item in requirements:
        versions.setdefault(item.name, set()).add(item.version)
    return versions


def gem_versions(gems):
    versions = {"bundler": {gems.bundler_version}}
    for name, version in gems.specs:
        versions.setdefault(name, set()).add(version.partition("-")[0])
    return versions


def pip_names(requires_dist):
    return {
        normalized_name(re.match(r"[A-Za-z0-9._-]+", requirement).group(0))
        for requirement in requires_dist or []
    }


def package_changes(old, new):
    changes = []
    for name in sorted(new):
        if name not in old:
            changes.append(f"new {name} {', '.join(sorted(new[name]))}")
    updated = sum(1 for name in new if name in old and new[name] != old[name])
    removed = sum(1 for name in old if name not in new)
    if updated:
        changes.append(f"{updated} updated")
    if removed:
        changes.append(f"{removed} removed")
    return changes


def version_numbers(version):
    return [int(number) for number in re.findall(r"\d+", re.split(r"[-+]", version)[0])]


# An older version is a published one too: only a warning shows that a fixed vulnerability is back
def package_downgrades(old, new):
    downgrades = []
    for name in sorted(old.keys() & new.keys()):
        removed = sorted(old[name] - new[name], key=version_numbers)
        added = sorted(new[name] - old[name], key=version_numbers)
        if (
            removed
            and added
            and version_numbers(added[0]) < version_numbers(removed[0])
        ):
            downgrades.append(
                f"{name} goes back from {', '.join(removed)} to {', '.join(added)}"
            )
    return downgrades


def compare_packages(report, old, new):
    report.changes = package_changes(old, new)
    report.warnings += package_downgrades(old, new)


def asset_changes(lock, base):
    changes = Counter()
    for platform, entry in lock["platforms"].items():
        old_assets = generator.previous_assets(base, platform)
        for asset in entry["assets"]:
            if asset in old_assets:
                continue
            host = urllib.parse.urlsplit(asset["url"]).netloc
            kinds = ", ".join(item.partition(":")[0] for item in asset["verification"])
            version = entry.get("version") or asset.get("module_version")
            old = (((base or {}).get("platforms") or {}).get(platform) or {}).get(
                "version"
            )
            origin = f"{old} to " if old and old != version else ""
            changes[f"{origin}{version}, {host} ({kinds})"] += 1
    return [f"{change}, {count} asset(s)" for change, count in changes.items()]


class LockTarget:
    def __init__(self, name, file, resolved, find_problem, verify):
        self.name = name
        self.file = file
        self.resolved = resolved
        self.find_problem = find_problem
        self.verify = verify


def list_targets(verifier):
    targets = []
    for spec in load_native_specs():
        if spec.linter.get("disabled") is True:
            continue
        resolved = resolve_native_install(spec)
        method = resolved["method"]
        targets.append(
            LockTarget(
                spec.key,
                f"{spec.key}.json",
                resolved,
                partial(
                    generator.linter_lock_problem,
                    spec.key,
                    resolved,
                    generator.GENERATOR_VERSIONS.get(method, 1),
                ),
                partial(getattr(verifier, f"verify_{method}"), key=spec.key),
            )
        )
    for name, definition in load_runtime_catalog().items():
        if not (definition.get("provision") or {}).get("assets"):
            continue
        targets.append(
            LockTarget(
                f"runtime {name}",
                f"runtimes/{name}.json",
                runtime_provision_resolved(definition),
                partial(
                    generator.runtime_lock_problem,
                    name,
                    runtime_provision_resolved(definition),
                ),
                partial(
                    verifier.verify_assets,
                    archives_url=definition["provision"].get("archives_url"),
                ),
            )
        )
    return targets


def read_optional_lock(folder, file):
    if folder is None:
        return None
    try:
        return read_lock_file(os.path.join(folder, *file.split("/")))
    except FileNotFoundError:
        return None


# None when the lock did not change
def verify_target(target, base_folder):
    report = LockReport(target.name)
    try:
        lock = read_optional_lock(native_lock.locks_dir(), target.file)
        base = read_optional_lock(base_folder, target.file)
        if lock is None or lock == base:
            return None
        # A lock prepared for another version would be used, without any other verification, once
        # the descriptor has this version
        require(
            lock.get("spec_hash") == native_lock.compute_spec_hash(target.resolved),
            "the lock changed, and is not the one of its descriptor. When the descriptor has just "
            'changed, the "Native locks" workflow refreshes the lock: run this job again after it',
        )
        problem = target.find_problem(lock)
        require(problem is None, f"the content is not the generated one: {problem}")
        if "platforms" in lock:
            report.changes = asset_changes(lock, base)
        target.verify(report=report, resolved=target.resolved, lock=lock, base=base)
    except Exception as e:  # noqa: BLE001 - report every refused lock and continue
        logging.debug(target.name, exc_info=True)
        report.errors.append(describe_error(e))
    return report


def describe_error(error):
    if isinstance(error, NativeError):
        return str(error)
    if isinstance(error, (OSError, http.client.HTTPException)):
        return f"the upstream did not answer, run this job again: {error}"
    return f"{type(error).__name__}: {error}"


def read_bytes(folder, file):
    with open(os.path.join(folder, *file.split("/")), "rb") as f:
        return f.read()


# The lock of a disabled linter is not verified, and would be used once the linter is enabled again
def unknown_locks(targets, base_folder):
    folder = native_lock.locks_dir()
    files = generator.lock_files(folder) - {target.file for target in targets}
    base_files = generator.lock_files(base_folder) if base_folder else set()
    reports = []
    for file in sorted(files):
        if file in base_files and read_bytes(folder, file) == read_bytes(
            base_folder, file
        ):
            continue
        report = LockReport(file)
        report.errors.append(
            "no enabled linter nor runtime of the descriptors uses this lock"
        )
        reports.append(report)
    return reports


# The names and versions come from the pull request
def markdown_text(text):
    return re.sub(r"\s+", " ", re.sub(r"[`|<>]", "", text))


def write_summary(reports, path):
    lines = ["## Native locks changed by this pull request", ""]
    if not reports:
        lines += ["None.", ""]
    else:
        lines += ["| Lock | Changes | Result |", "|------|---------|--------|"]
    details = []
    for report in reports:
        new = [change for change in report.changes if change.startswith("new ")]
        others = [change for change in report.changes if change not in new]
        if new:
            others.insert(0, f"{len(new)} new package(s)")
            shown = new[:SUMMARY_NEW_PACKAGES]
            if len(new) > len(shown):
                shown.append(f"... and {len(new) - len(shown)} others")
            details.append((report.name, shown))
        messages = report.errors or report.warnings
        status = "refused" if report.errors else "verified"
        result = ": ".join([status, "; ".join(messages)]) if messages else status
        lines.append(
            f"| {markdown_text(report.name)} | {markdown_text('; '.join(others))} "
            f"| {markdown_text(result)} |"
        )
    for name, changes in details:
        title = f"New packages of {markdown_text(name)}"
        lines += ["", f"<details><summary>{title}</summary>", ""]
        lines += [f"- `{markdown_text(change)}`" for change in changes]
        lines += ["", "</details>"]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def log_reports(reports):
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    for report in reports:
        logging.info(
            f"{report.name}: {'REFUSED' if report.errors else 'verified'} "
            f"({'; '.join(report.changes) or 'no new download'})"
        )
        for level, messages in (("error", report.errors), ("warning", report.warnings)):
            for message in messages:
                logging.log(logging.getLevelName(level.upper()), f"  {message}")
                if on_github:
                    title = generator.annotation_escape(
                        f"Native lock {report.name}", is_property=True
                    )
                    sys.stdout.write(
                        f"::{level} title={title}::{generator.annotation_escape(message)}\n"
                    )
    sys.stdout.flush()


def verify_locks(base_folder):
    folder = tempfile.mkdtemp(prefix="native-lock-verify-")
    verifier = Verifier(folder)
    try:
        targets = list_targets(verifier)
        with ThreadPoolExecutor(max_workers=LOCK_WORKERS) as pool:
            reports = list(
                pool.map(lambda target: verify_target(target, base_folder), targets)
            )
        reports = [report for report in reports if report is not None]
        return reports + unknown_locks(targets, base_folder)
    finally:
        verifier.registry_pool.shutdown()
        shutil.rmtree(folder, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare the changed native locks with their upstream"
    )
    parser.add_argument(
        "--base-locks",
        metavar="FOLDER",
        help="native-locks folder of the base branch: only the entries that are not there are "
        "verified (default: all of them)",
    )
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    reports = verify_locks(options.base_locks)
    log_reports(reports)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        write_summary(reports, summary_file)
    refused = [report.name for report in reports if report.errors]
    if refused:
        logging.error(f"{len(refused)} native lock(s) refused: {', '.join(refused)}")
        return 1
    logging.info(f"{len(reports)} changed native lock(s), all verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
