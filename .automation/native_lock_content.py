# Content of a native lock that derives from the descriptors: written by the generator
# (native_lock.py), and compared with the locks of the repository by `native_lock.py --check`.
#
# No network: the hashes themselves are compared with the upstream by native_lock_verify.py. What a
# lock can contain is closed: a field, a platform or a source not expected here is a problem.
import json
import os
import re

from megalinter.native import lock as native_lock
from megalinter.native.resolve import (
    NATIVE_PLATFORMS,
    platform_native_install,
    render_asset_template,
)

NPM_REGISTRY = "https://registry.npmjs.org/"
RUBYGEMS_REGISTRY = "https://rubygems.org"
# Kinds of verification recorded in the locks
BUILD_ATTESTATION = "github_attestation"
RELEASE_ATTESTATION = "github_release_attestation"
NUGET_VERIFICATION = ["nuget_registry_sha512"]
POWERSHELL_VERIFICATION = ["powershell_gallery_pinned_on_first_download"]

RELEASE_TAG_REGEX = re.compile(r"/releases/download/([^/]+)/")
SHA256_REGEX = re.compile(r"[0-9a-f]{64}")
# 64 bytes in base64
SHA512_INTEGRITY_REGEX = re.compile(r"sha512-([A-Za-z0-9+/]{86}==)")
# 32 bytes in base64
GO_SUM_REGEX = re.compile(r"h1:([A-Za-z0-9+/]{43}=)")
EXACT_VERSION_REGEX = re.compile(r"\d+\.\d+\.\d+\S*")

COMMON_KEYS = {"@generated", "format", "generator", "linter", "method", "spec_hash"}
RUNTIME_KEYS = {"@generated", "format", "platforms", "runtime", "spec_hash"}


class ContentError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ContentError(message)


def is_hash(regex, value):
    match = regex.fullmatch(value) if isinstance(value, str) else None
    # A placeholder (only zeros) has the right shape, but is not a hash
    return match is not None and len(set(match.group(match.lastindex or 0))) > 2


def normalized_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def asset_for_platform(effective, platform):
    assets = effective.get("assets") or {}
    return assets.get(platform) or assets.get("any")


def binary_asset_fields(asset, version):
    fields = {
        "url": render_asset_template(asset["url"], version),
        "archive": asset.get("archive", "none"),
    }
    for optional in ("strip_components", "name"):
        if asset.get(optional):
            fields[optional] = asset[optional]
    return fields


def nuget_fields(package, version):
    lower = package.lower()
    name = f"{lower}.{version.lower()}.nupkg"
    return {
        "url": f"https://api.nuget.org/v3-flatcontainer/{lower}/{version.lower()}/{name}",
        "name": name,
    }


def powershell_module_fields(package, default_version):
    name, _, pinned = package.partition("@")
    version = pinned or default_version
    return {
        "url": f"https://www.powershellgallery.com/api/v2/package/{name}/{version}",
        "module": name,
        "module_version": version,
    }


def parse_npm_package(package):
    name, _, version = package.rpartition("@")
    if name == "":
        return package, "latest"
    return name, version


def npm_package_json(key, packages):
    return {
        "name": "megalinter-native-" + key.lower(),
        "version": "0.0.0",
        "private": True,
        "dependencies": dict(parse_npm_package(package) for package in packages),
    }


def gemfile_content(packages):
    gemfile = f'source "{RUBYGEMS_REGISTRY}"\n'
    for package in packages:
        name, _, version = package.partition(":")
        gemfile += f'gem "{name}"' + (f', "{version}"' if version else "") + "\n"
    return gemfile


def provenance_identity(cosign, version):
    return render_asset_template(
        cosign.get("identity") or cosign["identity_regexp"], version
    )


# Every `verification` the generator can write for this provenance, strongest first
def allowed_verifications(provenance, version, url):
    if provenance.get("unverified"):
        return [["unverified: " + provenance["unverified"]]]
    verification = []
    if provenance.get("checksums_url"):
        verification.append("checksums_url")
    if provenance.get("cosign"):
        verification.append(
            "cosign:" + provenance_identity(provenance["cosign"], version)
        )
    if provenance.get("gpg"):
        verification.append("gpg:" + provenance["gpg"]["keyring"])
    repository = provenance.get("github_attestation")
    if not repository:
        return [verification]
    allowed = [[*verification, f"{BUILD_ATTESTATION}:{repository}"]]
    tag = RELEASE_TAG_REGEX.search(url)
    if tag:
        allowed.append(
            [*verification, f"{RELEASE_ATTESTATION}:{repository}@{tag.group(1)}"]
        )
    return allowed


def check_asset(asset, fields, verifications):
    for name, value in fields.items():
        require(
            asset.get(name) == value,
            f"{name} is {asset.get(name)!r}, the descriptor gives {value!r}",
        )
    unknown = asset.keys() - fields.keys() - {"sha256", "size", "verification"}
    require(not unknown, f"unexpected fields {sorted(unknown)}")
    require(is_hash(SHA256_REGEX, asset.get("sha256")), "sha256 is not valid")
    require(type(asset.get("size")) is int and asset["size"] > 0, "size is not valid")
    require(
        asset.get("verification") in verifications,
        f"verification is {asset.get('verification')!r}, not the one of the descriptor",
    )


def check_platforms(lock, platforms, expected_entry):
    require(
        isinstance(lock.get("platforms"), dict)
        and set(lock["platforms"]) == set(platforms),
        "the platforms are not the ones of the descriptor",
    )
    for platform, entry in lock["platforms"].items():
        fields, assets = expected_entry(platform)
        try:
            require(
                {key: value for key, value in entry.items() if key != "assets"}
                == fields,
                f"the descriptor gives {fields}",
            )
            require(
                isinstance(entry.get("assets"), list)
                and len(entry["assets"]) == len(assets),
                f"{len(assets)} asset(s) expected",
            )
            for asset, (asset_fields, verifications) in zip(
                entry["assets"], assets, strict=True
            ):
                check_asset(asset, asset_fields, verifications)
        except ContentError as e:
            raise ContentError(f"{platform}: {e}") from e


def check_binary(key, resolved, lock):
    def expected_entry(platform):
        effective = platform_native_install(resolved, platform)
        fields = binary_asset_fields(
            asset_for_platform(effective, platform), effective["version"]
        )
        verifications = allowed_verifications(
            effective["provenance"], effective["version"], fields["url"]
        )
        return {"version": resolved["version"]}, [(fields, verifications)]

    check_platforms(lock, resolved.get("platforms", []), expected_entry)


def check_dotnet_tool(key, resolved, lock):
    package, version = resolved["packages"][0], resolved["version"]
    check_platforms(
        lock,
        resolved.get("platforms", []),
        lambda platform: (
            {"package": package, "version": version},
            [(nuget_fields(package, version), [NUGET_VERIFICATION])],
        ),
    )


def check_powershell_module(key, resolved, lock):
    assets = [
        (
            powershell_module_fields(package, resolved.get("version")),
            [POWERSHELL_VERIFICATION],
        )
        for package in resolved["packages"]
    ]
    check_platforms(lock, resolved.get("platforms", []), lambda platform: ({}, assets))


def check_common(lock, *names, optional=()):
    common = lock.get("common")
    require(
        isinstance(common, dict)
        and set(names) <= common.keys() <= {*names, *optional},
        f"common must contain {', '.join(names)}",
    )
    return common


NPM_PATH_REGEX = re.compile(
    r"node_modules/(?:@[\w.~-]+/)?[\w.~-]+(?:/node_modules/(?:@[\w.~-]+/)?[\w.~-]+)*"
)
NPM_EDGE_FIELDS = ("dependencies", "optionalDependencies", "peerDependencies")
# `link` (a folder or a symbolic link instead of a package) is left out on purpose
NPM_ENTRY_KEYS = {
    *NPM_EDGE_FIELDS,
    "bin",
    "bundleDependencies",
    "cpu",
    "deprecated",
    "dev",
    "devDependencies",
    "devOptional",
    "engines",
    "extraneous",
    "funding",
    "hasInstallScript",
    "hasShrinkwrap",
    "inBundle",
    "integrity",
    "libc",
    "license",
    "name",
    "optional",
    "optionalPeer",
    "os",
    "peer",
    "peerDependenciesMeta",
    "resolved",
    "version",
    "workspaces",
}


def npm_package_name(path, entry):
    return entry.get("name") or path.rpartition("node_modules/")[2]


def npm_tarball_url(name, version):
    return f"{NPM_REGISTRY}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"


def npm_parent_path(path):
    return path.rpartition("node_modules/")[0].rstrip("/")


def npm_shrinkwrap_owner(path, packages):
    owner = None
    while path := npm_parent_path(path):
        if (packages.get(path) or {}).get("hasShrinkwrap"):
            owner = path
    return owner


# Same lookup as Node.js: from the folder of the package, up to the root
def find_npm_dependency(path, name, packages):
    while True:
        candidate = f"{path}/node_modules/{name}".lstrip("/")
        if candidate in packages:
            return candidate
        if not path:
            return None
        path = npm_parent_path(path)


# npm:<name>@<range> installs another package under the name of the dependency
def npm_dependency_target(name, version_range):
    if str(version_range).startswith("npm:"):
        return parse_npm_package(version_range.removeprefix("npm:"))[0]
    return name


def reachable_npm_packages(packages):
    reached = set()
    pending = [""]
    while pending:
        path = pending.pop()
        for field in NPM_EDGE_FIELDS:
            for name, version_range in (packages[path].get(field) or {}).items():
                found = find_npm_dependency(path, name, packages)
                if found is None:
                    continue
                target = npm_dependency_target(name, version_range)
                require(
                    npm_package_name(found, packages[found]) == target,
                    f"{found} is not {target}, that {path or 'the linter'} requires",
                )
                if found not in reached:
                    reached.add(found)
                    pending.append(found)
    return reached


def check_npm_entry(path, entry, packages):
    require(NPM_PATH_REGEX.fullmatch(path), "the path is not valid")
    unknown = entry.keys() - NPM_ENTRY_KEYS
    require(not unknown, f"unexpected fields {sorted(unknown)}")
    if entry.get("inBundle"):
        require(
            "resolved" not in entry and "integrity" not in entry,
            "a bundled package is not downloaded",
        )
        return
    url = npm_tarball_url(npm_package_name(path, entry), entry.get("version"))
    require(
        entry.get("resolved") == url,
        f"resolved is {entry.get('resolved')!r}, not {url}",
    )
    require(
        is_hash(SHA512_INTEGRITY_REGEX, entry.get("integrity")),
        "integrity is not a valid sha512",
    )


def check_npm(key, resolved, lock):
    common = check_common(lock, "package_json", "package_lock")
    package_json = npm_package_json(key, resolved["packages"])
    require(
        common["package_json"] == package_json,
        "package_json is not the one of the descriptor",
    )
    package_lock = dict(common["package_lock"])
    packages = package_lock.pop("packages")
    header = {name: package_json[name] for name in ("name", "version")}
    require(
        package_lock == {**header, "lockfileVersion": 3, "requires": True},
        "the header of package_lock is not valid",
    )
    dependencies = package_json["dependencies"]
    require(
        packages.get("") == {**header, "dependencies": dependencies},
        "the root of package_lock is not the one of the descriptor",
    )
    for path, entry in packages.items():
        if path == "":
            continue
        try:
            check_npm_entry(path, entry, packages)
        except ContentError as e:
            raise ContentError(f"{path}: {e}") from e
    for name, version in dependencies.items():
        locked = packages.get(f"node_modules/{name}")
        require(locked is not None, f"{name} is not locked")
        require(
            not EXACT_VERSION_REGEX.fullmatch(version) or locked["version"] == version,
            f"{name} is locked at {locked['version']}, the descriptor gives {version}",
        )
    for path in packages.keys() - {""} - reachable_npm_packages(packages):
        # npm also locks the development dependencies listed by the shrinkwrap of a package
        require(
            packages[path].get("extraneous") and npm_shrinkwrap_owner(path, packages),
            f"{path}: no locked package requires it",
        )


PIP_REQUIREMENT_REGEX = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9._,-]+\])?==([A-Za-z0-9.+!_-]+)"
    r"(?: ; (?!.* --)[\w.<>=!~*'\"(), +-]+)? \\"
)
PIP_HASH_REGEX = re.compile(r"    --hash=sha256:([0-9a-f]{64})( \\)?")
PIP_DECLARED_REGEX = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


class PipRequirement:
    def __init__(self, name, version):
        self.name = name
        self.version = version
        self.hashes = []


# Only the lines written by uv: an option (--index-url...), a URL or a file is refused
def parse_requirements(text):
    requirements = []
    hash_expected = False
    for line in text.splitlines():
        if hash_expected:
            match = PIP_HASH_REGEX.fullmatch(line)
            require(
                match and is_hash(SHA256_REGEX, match.group(1)),
                f"sha256 expected instead of {line!r}",
            )
            requirements[-1].hashes.append(match.group(1))
            hash_expected = match.group(2) is not None
            continue
        match = PIP_REQUIREMENT_REGEX.fullmatch(line)
        require(match, f"{line!r} is not a pinned package with its hashes")
        requirements.append(PipRequirement(normalized_name(match[1]), match[2]))
        hash_expected = True
    require(requirements and not hash_expected, "the requirements are not complete")
    return requirements


def declared_pip_names(packages):
    return [
        normalized_name(PIP_DECLARED_REGEX.match(package).group(1))
        for package in packages
    ]


def check_pip(key, resolved, lock):
    common = check_common(lock, "requirements", optional=["python_requires"])
    require(
        re.fullmatch(r">=\d+(\.\d+)*", common.get("python_requires", ">=3")),
        "python_requires is not valid",
    )
    requirements = parse_requirements(common["requirements"])
    for package, name in zip(
        resolved["packages"], declared_pip_names(resolved["packages"]), strict=True
    ):
        versions = {item.version for item in requirements if item.name == name}
        require(versions, f"{name} is not locked")
        pinned = native_lock.PINNED_PIP_PACKAGE_REGEX.match(package)
        require(
            pinned is None or versions == {pinned.group(2)},
            f"{name} is locked at {sorted(versions)}, the descriptor gives {package}",
        )


GEM_SPEC_REGEX = re.compile(r" {4}([\w.-]+) \(([\w.-]+)\)")
GEM_SPEC_DEPENDENCY_REGEX = re.compile(r" {6}([\w.-]+)(?: \([^()]+\))?")
GEM_DEPENDENCY_REGEX = re.compile(r" {2}([\w.-]+)(?: \(= ([\w.-]+)\))?")
GEM_CHECKSUM_REGEX = re.compile(r" {2}([\w.-]+) \(([\w.-]+)\) sha256=([0-9a-f]{64})")
GEM_PLATFORM_REGEX = re.compile(r" {2}([\w.-]+)")
GEM_BUNDLER_REGEX = re.compile(r" {3}(\d+(?:\.\d+)+)")
GEM_SECTIONS = ["GEM", "PLATFORMS", "DEPENDENCIES", "CHECKSUMS", "BUNDLED WITH"]


class GemfileLock:
    def __init__(self, text):
        sections = {}
        for block in text.strip("\n").split("\n\n"):
            title, *lines = block.split("\n")
            require(title not in sections, f"{title} is there twice")
            sections[title] = lines
        # Other sections (GIT, PATH, PLUGIN SOURCE) are other sources than the registry
        require(
            sorted(sections) == sorted(GEM_SECTIONS),
            f"the sections are {sorted(sections)}",
        )
        require(
            sections["GEM"][:2] == [f"  remote: {RUBYGEMS_REGISTRY}/", "  specs:"],
            f"the gems do not come only from {RUBYGEMS_REGISTRY}",
        )
        # {(name, version with its platform): names of its dependencies}
        self.specs = {}
        for line in sections["GEM"][2:]:
            dependency = GEM_SPEC_DEPENDENCY_REGEX.fullmatch(line)
            if dependency and self.specs:
                self.specs[next(reversed(self.specs))].append(dependency[1])
                continue
            spec = GEM_SPEC_REGEX.fullmatch(line)
            require(spec, f"unexpected line {line!r}")
            self.specs[spec.groups()] = []
        self.dependencies = dict(
            self.parse_lines(sections["DEPENDENCIES"], GEM_DEPENDENCY_REGEX)
        )
        self.checksums = {
            (name, version): sha256
            for name, version, sha256 in self.parse_lines(
                sections["CHECKSUMS"], GEM_CHECKSUM_REGEX
            )
        }
        # Bundler reads the lock line by line: a source is also read in the middle of these sections
        for _ in self.parse_lines(sections["PLATFORMS"], GEM_PLATFORM_REGEX):
            pass
        # Bundler installs this version of itself, then restarts with it
        bundler = list(self.parse_lines(sections["BUNDLED WITH"], GEM_BUNDLER_REGEX))
        require(len(bundler) == 1, "BUNDLED WITH must be one version")
        self.bundler_version = bundler[0][0]

    @staticmethod
    def parse_lines(lines, regex):
        for line in lines:
            match = regex.fullmatch(line)
            require(match, f"unexpected line {line!r}")
            yield match.groups()


def check_gem(key, resolved, lock):
    common = check_common(lock, "gemfile", "gemfile_lock")
    require(
        common["gemfile"] == gemfile_content(resolved["packages"]),
        "gemfile is not the one of the descriptor",
    )
    gems = GemfileLock(common["gemfile_lock"])
    declared = {}
    for package in resolved["packages"]:
        name, _, version = package.partition(":")
        declared[name] = version or None
    require(
        gems.dependencies == declared, "DEPENDENCIES are not the ones of the descriptor"
    )
    require(
        gems.checksums.keys() == gems.specs.keys()
        and all(is_hash(SHA256_REGEX, sha256) for sha256 in gems.checksums.values()),
        "every gem needs its checksum",
    )
    for name, version in declared.items():
        locked = {spec[1].partition("-")[0] for spec in gems.specs if spec[0] == name}
        require(locked, f"{name} is not locked")
        require(version is None or locked == {version}, f"{name} is not at {version}")
    edges = {}
    for (name, _), dependencies in gems.specs.items():
        edges.setdefault(name, set()).update(dependencies)
    unreachable = edges.keys() - reachable_names(declared, edges)
    require(not unreachable, f"no locked gem requires {sorted(unreachable)}")


def reachable_names(roots, edges):
    reached = set()
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name not in reached:
            reached.add(name)
            pending.extend(edges.get(name, ()))
    return reached


def check_go(key, resolved, lock):
    common = check_common(lock, "packages", "sums")
    require(
        common["packages"] == resolved["packages"]
        and common["sums"].keys() == set(resolved["packages"]),
        "the packages are not the ones of the descriptor",
    )
    require(
        all(is_hash(GO_SUM_REGEX, value) for value in common["sums"].values()),
        "every package needs its h1 checksum",
    )


def check_runtime_provided(key, resolved, lock):
    pass


CHECKERS = {
    "binary": (check_binary, "platforms"),
    "dotnet_tool": (check_dotnet_tool, "platforms"),
    "gem": (check_gem, "common"),
    "go": (check_go, "common"),
    "npm": (check_npm, "common"),
    "pip": (check_pip, "common"),
    "powershell_module": (check_powershell_module, "platforms"),
    "runtime_provided": (check_runtime_provided, None),
}


# First problem found in a lock that is up to date with its descriptor, None when it has none
def find_problem(check):
    try:
        check()
        return None
    except ContentError as e:
        return str(e)
    # A field is missing, or has another type than the one the generator writes
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        return f"malformed lock ({type(e).__name__}: {e})"


def linter_lock_problem(key, resolved, generator, lock):
    def check():
        method = resolved["method"]
        checker, content_key = CHECKERS[method]
        expected_keys = COMMON_KEYS | ({content_key} if content_key else set())
        require(lock.keys() == expected_keys, f"the fields are {sorted(lock)}")
        require(
            lock["@generated"] == native_lock.LOCK_HEADER
            and lock["format"] == native_lock.LOCK_FORMAT_VERSION
            and lock["linter"] == key
            and lock["method"] == method
            and type(lock["generator"]) is int
            # A higher number would prevent the next regeneration
            and 1 <= lock["generator"] <= generator,
            "the header is not valid",
        )
        checker(key, resolved, lock)

    return find_problem(check)


def runtime_lock_problem(name, resolved, lock):
    def check():
        require(lock.keys() == RUNTIME_KEYS, f"the fields are {sorted(lock)}")
        require(
            lock["@generated"] == native_lock.LOCK_HEADER
            and lock["format"] == native_lock.LOCK_FORMAT_VERSION
            and lock["runtime"] == name,
            "the header is not valid",
        )
        check_binary(name, resolved, lock)

    return find_problem(check)


def runtime_provision_resolved(definition):
    provision = definition["provision"]
    platforms = [p for p in NATIVE_PLATFORMS if p in (provision.get("assets") or {})]
    return {
        "version": provision["version"],
        "assets": provision["assets"],
        "provenance": provision.get("provenance") or {},
        "platforms": platforms,
    }


def lock_files(folder):
    return {
        os.path.relpath(os.path.join(parent, name), folder).replace(os.sep, "/")
        for parent, _, names in os.walk(folder)
        for name in names
    }


def read_lock_file(path):
    with open(path, "r", encoding="utf-8") as f:
        lock = json.load(f)
    if not isinstance(lock, dict):
        raise ValueError(f"{path} is not a JSON object")
    return lock
