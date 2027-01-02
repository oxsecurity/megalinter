import base64
import hashlib

from megalinter.tests.test_megalinter.native.native_lock_script import script


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def integrity(text):
    digest = hashlib.sha512(text.encode()).digest()
    return "sha512-" + base64.b64encode(digest).decode()


def with_header(key, resolved, content):
    return {
        "@generated": script.native_lock.LOCK_HEADER,
        "format": script.native_lock.LOCK_FORMAT_VERSION,
        "generator": script.GENERATOR_VERSIONS.get(resolved["method"], 1),
        "linter": key,
        "method": resolved["method"],
        "spec_hash": script.native_lock.compute_spec_hash(resolved),
        **content,
    }


BINARY = {
    "method": "binary",
    "version": "v1.2.0",
    "platforms": ["linux/amd64", "windows/amd64"],
    "assets": {
        "linux/amd64": {
            "url": "https://github.com/acme/tool/releases/download/{{VERSION}}/tool-{{VERSION_NO_V}}.tar.gz",
            "archive": "tar.gz",
            "strip_components": 1,
        },
        "windows/amd64": {
            "url": "https://github.com/acme/tool/releases/download/{{VERSION}}/tool.exe",
            "name": "tool.exe",
        },
    },
    "provenance": {"github_attestation": "acme/tool"},
}


def binary_lock():
    base = "https://github.com/acme/tool/releases/download/v1.2.0"
    verification = ["github_attestation:acme/tool"]
    linux = {
        "url": f"{base}/tool-1.2.0.tar.gz",
        "archive": "tar.gz",
        "strip_components": 1,
        "sha256": sha256("linux"),
        "size": 10,
        "verification": verification,
    }
    windows = {
        "url": f"{base}/tool.exe",
        "archive": "none",
        "name": "tool.exe",
        "sha256": sha256("windows"),
        "size": 11,
        "verification": verification,
    }
    platforms = {
        "linux/amd64": {"version": "v1.2.0", "assets": [linux]},
        "windows/amd64": {"version": "v1.2.0", "assets": [windows]},
    }
    return with_header("X_TOOL", BINARY, {"platforms": platforms})


def npm_entry(package, version, **fields):
    file = f"{package.split('/')[-1]}-{version}.tgz"
    return {
        "version": version,
        "resolved": f"https://registry.npmjs.org/{package}/-/{file}",
        "integrity": integrity(f"{package}@{version}"),
        **fields,
    }


NPM = {"method": "npm", "packages": ["@acme/tool@2.0.0"]}


def npm_lock():
    header = {"name": "megalinter-native-x_tool", "version": "0.0.0"}
    dependencies = {"@acme/tool": "2.0.0"}
    packages = {
        "": {**header, "dependencies": dependencies},
        "node_modules/@acme/tool": npm_entry(
            "@acme/tool",
            "2.0.0",
            dependencies={"left": "^1.0.0", "old": "npm:left@^0.9.0", "pack": "^3.0.0"},
        ),
        "node_modules/left": npm_entry("left", "1.1.0"),
        "node_modules/old": npm_entry("left", "0.9.1", name="left"),
        "node_modules/pack": npm_entry(
            "pack", "3.0.0", hasShrinkwrap=True, dependencies={"deep": "^1.0.0"}
        ),
        "node_modules/pack/node_modules/deep": npm_entry("deep", "1.0.0"),
        "node_modules/pack/node_modules/dev": npm_entry(
            "dev", "1.0.0", extraneous=True
        ),
    }
    return with_header(
        "X_TOOL",
        NPM,
        {
            "common": {
                "package_json": {
                    **header,
                    "private": True,
                    "dependencies": dict(dependencies),
                },
                "package_lock": {
                    **header,
                    "lockfileVersion": 3,
                    "requires": True,
                    "packages": packages,
                },
            }
        },
    )


PIP = {
    "method": "pip",
    "packages": ["Tool_Box[extra]==1.0", "plugin>=2"],
    "requires": [{"runtime": "python", "version": ">=3.10"}],
}


def pip_requirement(name, version, *files, marker=""):
    hashes = " \\\n".join(f"    --hash=sha256:{sha256(file)}" for file in files)
    return f"{name}=={version}{marker} \\\n{hashes}\n"


def pip_lock():
    requirements = (
        pip_requirement("plugin", "2.1", "plugin.whl")
        + pip_requirement("tool-box[extra]", "1.0", "tool.whl", "tool.tar.gz")
        + pip_requirement(
            "typing-extensions",
            "4.0",
            "typing.whl",
            marker=" ; python_full_version == '3.11.*'",
        )
    )
    return with_header("X_TOOL", PIP, {"common": {"requirements": requirements}})


GEM = {"method": "gem", "packages": ["tool:1.0.0"]}


def gem_lock():
    gemfile_lock = f"""GEM
  remote: https://rubygems.org/
  specs:
    json (3.0.0)
    json (3.0.0-x86_64-linux)
    tool (1.0.0)
      json (>= 2.3, < 4)

PLATFORMS
  ruby
  x86_64-linux

DEPENDENCIES
  tool (= 1.0.0)

CHECKSUMS
  json (3.0.0) sha256={sha256("json")}
  json (3.0.0-x86_64-linux) sha256={sha256("json linux")}
  tool (1.0.0) sha256={sha256("tool")}

BUNDLED WITH
   2.6.9
"""
    gemfile = 'source "https://rubygems.org"\ngem "tool", "1.0.0"\n'
    return with_header(
        "X_TOOL", GEM, {"common": {"gemfile": gemfile, "gemfile_lock": gemfile_lock}}
    )


DOTNET = {
    "method": "dotnet_tool",
    "version": "1.4.3",
    "packages": ["Acme.Tool"],
    "platforms": ["linux/amd64"],
}


def dotnet_lock():
    asset = {
        "url": "https://api.nuget.org/v3-flatcontainer/acme.tool/1.4.3/acme.tool.1.4.3.nupkg",
        "name": "acme.tool.1.4.3.nupkg",
        "sha256": sha256("nupkg"),
        "size": 12,
        "verification": ["nuget_registry_sha512"],
    }
    entry = {"package": "Acme.Tool", "version": "1.4.3", "assets": [asset]}
    return with_header("X_TOOL", DOTNET, {"platforms": {"linux/amd64": entry}})


POWERSHELL = {
    "method": "powershell_module",
    "version": "1.25.0",
    "packages": ["AcmeModule"],
    "platforms": ["linux/amd64"],
}


def powershell_lock():
    asset = {
        "url": "https://www.powershellgallery.com/api/v2/package/AcmeModule/1.25.0",
        "module": "AcmeModule",
        "module_version": "1.25.0",
        "sha256": sha256("module"),
        "size": 13,
        "verification": ["powershell_gallery_pinned_on_first_download"],
    }
    return with_header(
        "X_TOOL", POWERSHELL, {"platforms": {"linux/amd64": {"assets": [asset]}}}
    )


GO_PACKAGE = "github.com/Acme/tool/cmd@v1.0.0"
GO = {"method": "go", "version": "v1.0.0", "packages": [GO_PACKAGE]}


def go_sum(text):
    return "h1:" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


def go_lock():
    return with_header(
        "X_TOOL",
        GO,
        {"common": {"packages": [GO_PACKAGE], "sums": {GO_PACKAGE: go_sum("go")}}},
    )


LOCKS = [
    (BINARY, binary_lock),
    (NPM, npm_lock),
    (PIP, pip_lock),
    (GEM, gem_lock),
    (DOTNET, dotnet_lock),
    (POWERSHELL, powershell_lock),
    (GO, go_lock),
]
