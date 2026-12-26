#!/usr/bin/env python3
# Native mode results cache: the files that a linter found without any problem are
# not linted again by the next runs while they, the configuration and the linter
# stay the same. Only for the linters declaring native_results_cache in their
# descriptor: the ones whose result on a file depends only on its content and on
# the configuration files (none of them reads the other files of the repository)
import hashlib
import json
import logging
import os
import posixpath
import re
import tempfile
import time
from urllib.parse import unquote

from megalinter import config, utils_sarif
from megalinter.__about__ import __version__
from megalinter.native.context import cache_dir, megalinter_home

RESULTS_CACHE_FORMAT = 1
# A file modified this recently could be modified again with the same size and
# modification time (coarse file system timestamps): its content is checked next time
RACY_MODIFICATION_NS = 3 * 1_000_000_000
# The configuration files are searched for the paths of other ones in their first
# characters only (generated bundles can be huge), and each value in its first ones
MAX_CONFIG_CHARACTERS = 1_000_000
MAX_VALUE_CHARACTERS = 4_000
# Value of a property in any format: a quoted string, or a list between brackets
QUOTED_VALUE_REGEX = re.compile(r"""\s*(?:"[^"\n]*"|'[^'\n]*'|\[[^\]]*\])""")
# Value of a property starting a line (YAML): the next lines (list, or value alone on its
# line), or the end of the line. The properties of an object are searched by themselves
UNQUOTED_VALUE_REGEX = re.compile(
    r"""[ \t]*(?:\#.*)?(?=\n)(?:\n[ \t]*(?:(?:\#|-[ \t]).*)?(?=\n|\Z))*(?:\n[ \t]+[^\s{].*)?"""
    r"""|[ \t]*[^\s{].*"""
)
VALUE_ITEM_REGEX = re.compile(r""""([^"\n]+)"|'([^'\n]+)'|([^\s"',\[\]{}]+)""")
# Configuration file whose whole content is the path of another one
PATH_ONLY_REGEX = re.compile(r"""["']?(\.{1,2}/[^"'\n]+)["']?""")
RELATIVE_IMPORT_REGEX = re.compile(
    r"""\b(?:from|import|require(?:\.resolve)?)\s*(?:\(\s*)?["'](\.{1,2}(?:/[^"'\n]*)?)["']"""
)
IMPORT_EXTENSIONS = (".js", ".cjs", ".mjs", ".json", ".ts", ".cts", ".mts")
IMPORT_SUFFIXES = (
    "",
    *IMPORT_EXTENSIONS,
    *(f"/index{extension}" for extension in IMPORT_EXTENSIONS),
)


class ResultsCache:
    def __init__(self, linter):
        self.linter = linter
        self.workspace = os.path.abspath(linter.workspace)
        self.cache_file = os.path.join(
            cache_dir(megalinter_home(linter.request_id)),
            "results",
            linter.name,
            hashlib.sha256(self.workspace.encode("utf-8")).hexdigest()[:16] + ".json",
        )
        self.key = self.compute_key()
        self.entries = self.load_entries()
        self.unchanged_files = []
        self.stats_before_run = {}

    # Everything a result depends on, except the content of the linted file
    def compute_key(self):
        linter = self.linter
        install_dir = (
            linter.native_toolchain.install_dir
            if linter.native_toolchain is not None
            else None
        )
        variable_prefixes = (f"{linter.name}_", f"{linter.descriptor_id}_")
        variables = {
            name: value
            # A copy: linters running in other threads can set variables meanwhile
            for name, value in dict(config.get(linter.request_id)).items()
            if name.startswith(variable_prefixes)
        }
        discovered_config_files = self.discovered_config_files()
        payload = {
            "format": RESULTS_CACHE_FORMAT,
            "megalinter": __version__,
            "linter": linter.name,
            "install_dir": install_dir,
            "linter_version": linter.get_linter_version(),
            "class": type(linter).__name__,
            "cli_lint_mode": linter.cli_lint_mode,
            "apply_fixes": linter.apply_fixes,
            "sarif": [linter.output_sarif, linter.cli_sarif_args],
            "arguments": [
                linter.cli_executable,
                linter.cli_lint_extra_args,
                linter.cli_lint_user_args,
                linter.cli_config_extra_args,
                linter.cli_lint_extra_args_after,
                linter.cli_lint_mode_file_extra_args_after,
                linter.cli_lint_mode_list_of_files_extra_args_after,
                linter.cli_command_remove_args,
            ],
            "config_file": self.file_digest(linter.config_file),
            "ignore_file": self.file_digest(linter.ignore_file),
            "discovered_config_files": discovered_config_files,
            "extended_config_files": self.extended_config_files(
                [linter.config_file, *(path for path, _ in discovered_config_files)]
            ),
            "variables": variables,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    # Configuration files the linter finds by itself, in the folder of a linted file
    # or in one of its parents, up to the workspace root and above it (a workspace can
    # be a sub-folder of a repository, whose root holds the configuration)
    def discovered_config_files(self):
        names = (self.linter.native_results_cache or {}).get("config_files", [])
        if len(names) == 0:
            return []
        folders = {""}
        for file in self.linter.files:
            folder = os.path.dirname(file)
            while folder not in folders:
                folders.add(folder)
                folder = os.path.dirname(folder)
        parent = os.path.dirname(self.workspace)
        while True:
            folders.add(parent)
            if os.path.dirname(parent) == parent:
                break
            parent = os.path.dirname(parent)
        found = []
        for folder in sorted(folders):
            for name in names:
                path = os.path.join(folder, name)
                if os.path.isfile(self.absolute(path)):
                    found.append([path, self.file_digest(path)])
        return found

    # Files the configuration files refer to (config_path_properties of the descriptor,
    # and relative imports), and the ones these files refer to. The shared configurations
    # installed as packages have no path: they are not followed
    def extended_config_files(self, config_files):
        to_read = [self.absolute(path) for path in config_files if path is not None]
        seen = set(to_read)
        extended = []
        while to_read:
            config_file = to_read.pop()
            for path in self.extended_paths(config_file):
                if path not in seen:
                    seen.add(path)
                    to_read.append(path)
                    extended.append(self.file_digest(path))
        return sorted(extended)

    def extended_paths(self, config_file):
        try:
            with open(config_file, "r", encoding="utf-8-sig", errors="replace") as file:
                content = file.read(MAX_CONFIG_CHARACTERS)
        except OSError:
            return []
        names = self.config_path_values(content)
        names.update(RELATIVE_IMPORT_REGEX.findall(content))
        path_only = PATH_ONLY_REGEX.fullmatch(content.strip())
        if path_only is not None:
            names.add(path_only.group(1))
        # Relative to the configuration file, to its real folder when it is a symbolic link
        # (Node.js imports), or to the working directory
        folders = {
            os.path.dirname(config_file),
            os.path.dirname(os.path.realpath(config_file)),
            self.workspace,
        }
        # Node.js also resolves the paths without extension
        paths = {
            os.path.normpath(os.path.join(folder, os.path.expanduser(name + suffix)))
            for name in names
            for suffix in (
                IMPORT_SUFFIXES if name.startswith((".", "/", "~/")) else ("",)
            )
            for folder in folders
        }
        return sorted(path for path in paths if os.path.isfile(path))

    # Values of the properties that the descriptor declares as paths of other files
    def config_path_values(self, content):
        properties = (self.linter.native_results_cache or {}).get(
            "config_path_properties", []
        )
        if len(properties) == 0:
            return set()
        names = set()
        for match in re.finditer(
            r"""(?m)(?:(?P<line_start>^[ \t{"']*)|[ \t{,"'])(?:"""
            + "|".join(re.escape(name) for name in properties)
            + r""")["']?\s*[:=]""",
            content,
        ):
            start, end = match.end(), match.end() + MAX_VALUE_CHARACTERS
            text = content[start:end]
            value = QUOTED_VALUE_REGEX.match(text)
            if value is None and match.group("line_start") is not None:
                value = UNQUOTED_VALUE_REGEX.match(text)
            if value is None:
                continue
            names.update(
                next(group for group in item.groups() if group)
                for item in VALUE_ITEM_REGEX.finditer(value.group())
            )
            # Paths without quotes can contain spaces
            names.update(
                re.sub(r"^-\s+|\s#.*$", "", line.strip()).strip()
                for line in value.group().splitlines()
            )
        return names

    def absolute(self, path):
        return path if os.path.isabs(path) else os.path.join(self.workspace, path)

    def file_digest(self, path):
        if path is None:
            return None
        absolute_path = self.absolute(path)
        if not os.path.isfile(absolute_path):
            return [path, None]
        digest = hashlib.sha256()
        try:
            with open(absolute_path, "rb") as file:
                for chunk in iter(lambda: file.read(1024 * 1024), b""):
                    digest.update(chunk)
        # The linter reports the files that can not be read: the run must not stop here
        except OSError:
            return [path, None]
        return [path, digest.hexdigest()]

    def file_stat(self, file):
        try:
            stat = os.stat(self.absolute(file))
        except OSError:
            return None
        return [stat.st_size, stat.st_mtime_ns]

    def load_entries(self):
        try:
            with open(self.cache_file, "r", encoding="utf-8") as file:
                content = json.load(file)
        except (OSError, ValueError):
            return {}
        if not isinstance(content, dict) or content.get("key") != self.key:
            return {}
        entries = content.get("files", {})
        if not isinstance(entries, dict):
            return {}
        # Entries are [size, modification time, sha256]: any other one is ignored
        return {
            file: entry
            for file, entry in entries.items()
            if isinstance(entry, list)
            and len(entry) == 3
            and isinstance(entry[0], int)
            and isinstance(entry[1], int)
            and isinstance(entry[2], str)
        }

    # A file is unchanged when its size and modification time are the recorded
    # ones, or else when its content has the recorded digest
    def is_unchanged(self, file):
        entry = self.entries.get(file)
        if entry is None:
            return False
        stat = self.file_stat(file)
        if stat is None:
            return False
        if stat == entry[0:2]:
            return True
        digest = self.file_digest(file)[1]
        if digest != entry[2]:
            return False
        self.entries[file] = [*stat, digest]
        return True

    # Splits the files of the linter: the ones to lint, and the unchanged ones
    def select_files_to_lint(self, files):
        self.unchanged_files = [file for file in files if self.is_unchanged(file)]
        unchanged = set(self.unchanged_files)
        files_to_lint = [file for file in files if file not in unchanged]
        for file in files_to_lint:
            self.entries.pop(file, None)
            self.stats_before_run[file] = self.file_stat(file)
        if len(self.unchanged_files) > 0:
            logging.info(
                f"[Results cache] {self.linter.name}: {len(self.unchanged_files)} of "
                f"{len(files)} files are unchanged since they were linted without any "
                "problem: they are not linted again (disable with "
                f"{self.linter.name}_NATIVE_RESULTS_CACHE: false)"
            )
        return files_to_lint

    # Files modified during the run (fixed by a formatter...) are linted again next time
    def record_success(self, files):
        now_ns = time.time_ns()
        for file in files:
            stat = self.file_stat(file)
            if stat is None or stat != self.stats_before_run.get(file):
                continue
            digest = self.file_digest(file)[1]
            if now_ns - stat[1] < RACY_MODIFICATION_NS:
                stat = [stat[0], 0]
            self.entries[file] = [*stat, digest]

    # After a successful run: some linters succeed while reporting warnings (yamllint
    # exits 0 with warnings only), so the files the output names are not recorded
    def record_successful_run(self, files, output):
        mentioned = self.mentioned_files(files, output or "")
        self.record_success([file for file in files if file not in mentioned])

    # After a run with problems: when the linter checks every file and names each
    # file with a problem in its output (failed_files_in_output), the files it does
    # not name had none. An output naming no linted file (invalid configuration,
    # crash...) gives no information: nothing is recorded
    def record_files_absent_from_output(self, files, output):
        if self.linter.native_results_cache.get("failed_files_in_output") is not True:
            return
        mentioned = self.mentioned_files(files, output or "")
        if len(mentioned) == 0:
            return
        self.record_success([file for file in files if file not in mentioned])

    # Files the output of the linter names, or the SARIF findings are about
    def mentioned_files(self, files, output):
        mentioned = {file for file in files if self.is_in_output(file, output)}
        return mentioned | self.files_with_sarif_findings(files)

    # With SARIF, the findings say which files have a problem. The SARIF of a file
    # lint mode run is the one of the last file: any finding is about that file. A
    # finding without a file can not be attributed: no file is recorded then
    def files_with_sarif_findings(self, files):
        if self.linter.output_sarif is not True:
            return set()
        findings = (
            utils_sarif.extract_findings(self.linter.sarif_output_file, self.workspace)
            or []
        )
        if len(findings) == 0:
            return set()
        if self.linter.cli_lint_mode == "file" or any(
            "file" not in finding for finding in findings
        ):
            return set(files)
        named = set()
        for finding in findings:
            path = finding["file"].replace("\\", "/")
            for form in (path, unquote(path)):
                named.add(posixpath.normpath(form))
        return {
            file
            for file in files
            if posixpath.normpath(file.replace("\\", "/")) in named
        }

    def is_in_output(self, file, output):
        absolute_file = self.absolute(file)
        forms = {file, absolute_file, os.path.normpath(file)}
        forms |= {form.replace("\\", "/") for form in forms}
        forms |= {form.replace("/", "\\") for form in forms}
        return any(form in output for form in forms)

    def save(self):
        folder = os.path.dirname(self.cache_file)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        file_descriptor, temp_file = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as file:
            json.dump({"key": self.key, "files": self.entries}, file)
        os.replace(temp_file, self.cache_file)


def is_results_cache_enabled(linter):
    if (
        linter.native_results_cache is None
        or linter.native_toolchain is None
        or linter.cli_lint_mode not in ("file", "list_of_files")
    ):
        return False
    linter_value = config.get(
        linter.request_id, f"{linter.name}_NATIVE_RESULTS_CACHE", ""
    )
    if linter_value != "":
        return linter_value == "true"
    return config.get(linter.request_id, "NATIVE_RESULTS_CACHE", "true") == "true"
