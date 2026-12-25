#!/usr/bin/env python3
# Git hooks of native mode: MegaLinter installs them itself, without the pre-commit framework.
#
# - The hook calls the Python of the verified MegaLinter install by its absolute path, in
#   isolated mode (-I): nothing is resolved from the repository, npx is not used
# - It lints what is committed: the files staged with other unstaged changes are replaced by
#   their staged content during the run. Their content is saved before in MEGALINTER_HOME, and
#   put back in any case. After a crash, the next run puts it back
# - MegaLinter never installs anything while a commit waits
import contextlib
import hashlib
import json
import logging
import os
import shlex
import shutil
import stat
import subprocess
import sys
import time

from megalinter import linter_processes
from megalinter.native.context import NativeError

HOOK_NAMES = ("pre-commit", "pre-push")
DEFAULT_HOOKS = ("pre-commit",)
HOOK_MARKER = "# Installed by MegaLinter"
BACKUP_SUFFIX = ".megalinter-backup"
REINSTALL_COMMAND = "npx mega-linter-runner@beta --install-hooks"
FILE_MODES = (b"100644", b"100755")
# Git LFS uploads the files from its own pre-push hook: without it, the pushed files are lost
GIT_LFS_CALLS = (b"git lfs", b"git-lfs")
# Variables git defines for its hooks: MegaLinter and the linters must not inherit them
GIT_LOCAL_VARIABLES = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_PREFIX",
    "GIT_WORK_TREE",
)


def run_git(workspace, arguments, env=None, input_data=None, check=True):
    result = subprocess.run(
        ["git", *arguments],
        cwd=workspace,
        env=env,
        input=input_data,
        stdin=subprocess.DEVNULL if input_data is None else None,
        capture_output=True,
        check=False,
    )
    if check and result.returncode != 0:
        error = result.stderr.decode("utf-8", "replace").strip()
        raise NativeError(f"git {arguments[0]} failed: {error}")
    return result.stdout


def split_names(output):
    return [os.fsdecode(name) for name in output.split(b"\0") if name]


def check_repository_root(workspace):
    output = run_git(workspace, ["rev-parse", "--show-toplevel"], check=False)
    root = os.fsdecode(output.strip())
    if root == "":
        raise NativeError(f"{workspace} is not a git repository")
    if not os.path.samefile(root, workspace):
        raise NativeError(f"Install the hooks from the root of the repository: {root}")


# ---- Installation ----


def hooks_folder(workspace):
    configured = run_git(workspace, ["config", "--get", "core.hooksPath"], check=False)
    if configured.strip():
        raise NativeError(
            f"core.hooksPath is defined ({os.fsdecode(configured.strip())}): the hooks of this "
            "repository are managed by another tool (husky...). Call MegaLinter from it, or "
            "remove this setting: git config --unset core.hooksPath"
        )
    folder = os.fsdecode(
        run_git(workspace, ["rev-parse", "--git-path", "hooks"]).strip()
    )
    return os.path.abspath(os.path.join(workspace, folder))


def shell_path(path):
    return shlex.quote(os.path.abspath(path).replace("\\", "/"))


def is_git_lfs_hook(path):
    if "pre-push" not in os.path.basename(path) or not os.path.isfile(path):
        return False
    with open(path, "rb") as file:
        content = file.read()
    return any(call in content for call in GIT_LFS_CALLS)


# next_hook: hook that must still run, with the same arguments and input, after the linters
def build_hook_script(hook, home, python=None, next_hook=None):
    call = f'"$python" -I -m megalinter.cli hook {hook}'
    run = f"exec {call}"
    if next_hook is not None:
        run = "\n".join(
            [
                'input="$(cat)"',
                f"printf '%s\\n' \"$input\" | {call} || exit $?",
                f'printf \'%s\\n\' "$input" | {shell_path(next_hook)} "$@"',
            ]
        )
    return f"""#!/bin/sh
{HOOK_MARKER} (mega-linter-runner --install-hooks). Remove it with --uninstall-hooks
python={shell_path(python or sys.executable)}
MEGALINTER_HOME={shell_path(home)}
export MEGALINTER_HOME
if [ ! -x "$python" ]; then
  echo "MegaLinter is not installed anymore in $python." >&2
  echo "Run: {REINSTALL_COMMAND} (or use git with --no-verify to skip the hook)" >&2
  exit 1
fi
{run}
"""


def is_megalinter_hook(path):
    if not os.path.isfile(path):
        return False
    with open(path, "rb") as file:
        return HOOK_MARKER.encode() in file.read(4096)


def install_hooks(workspace, home, names, force=False):
    check_repository_root(workspace)
    folder = hooks_folder(workspace)
    paths = {name: os.path.join(folder, name) for name in names}
    # Everything is checked before anything is written
    for name, path in paths.items():
        if not os.path.lexists(path) or is_megalinter_hook(path):
            continue
        if force is not True:
            raise NativeError(
                f"A {name} hook already exists: {path}. It was not changed. Add --force to "
                + (
                    "run it after the linters"
                    if is_git_lfs_hook(path)
                    else f"replace it (it is kept in {name}{BACKUP_SUFFIX})"
                )
                + ". --uninstall-hooks puts it back"
            )
        if os.path.lexists(path + BACKUP_SUFFIX):
            raise NativeError(f"{path}{BACKUP_SUFFIX} already exists: move it first")
    os.makedirs(folder, exist_ok=True)
    for name, path in paths.items():
        if os.path.lexists(path) and not is_megalinter_hook(path):
            os.replace(path, path + BACKUP_SUFFIX)
        kept_hook = path + BACKUP_SUFFIX
        script = build_hook_script(
            name, home, next_hook=kept_hook if is_git_lfs_hook(kept_hook) else None
        )
        temp_path = path + ".megalinter-tmp"
        with open(temp_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(script)
        os.chmod(temp_path, 0o755)
        os.replace(temp_path, path)
    return list(paths.values())


# Hooks of MegaLinter already in the repository: the ones an upgrade renews
def installed_hooks(workspace):
    folder = hooks_folder(workspace)
    return [
        name for name in HOOK_NAMES if is_megalinter_hook(os.path.join(folder, name))
    ]


def uninstall_hooks(workspace, home):
    check_repository_root(workspace)
    recover(workspace, home)
    folder = hooks_folder(workspace)
    removed = []
    for name in HOOK_NAMES:
        path = os.path.join(folder, name)
        if not is_megalinter_hook(path):
            continue
        os.remove(path)
        if os.path.lexists(path + BACKUP_SUFFIX):
            os.replace(path + BACKUP_SUFFIX, path)
        removed.append(name)
    return removed


# ---- Staged files ----


def is_merging(workspace, env):
    head = run_git(
        workspace, ["rev-parse", "-q", "--verify", "MERGE_HEAD"], env, check=False
    )
    return head.strip() != b""


# Regular files added or modified by the commit: no deletion, symbolic link or submodule
def list_staged_files(workspace, env):
    output = run_git(
        workspace,
        ["diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff"]
        + ["--diff-filter=ACMT", "--ignore-submodules=all"],
        env,
    )
    fields = output.split(b"\0")
    files = []
    for metadata, name in zip(fields[0::2], fields[1::2]):
        if metadata.split(b" ")[1] in FILE_MODES:
            files.append(os.fsdecode(name))
    if len(files) > 0 and is_merging(workspace, env):
        # The files taken as they are from the merged branch are not the work of the user
        merged = diff_names(workspace, env, "--cached", "MERGE_HEAD")
        files = [name for name in files if name in merged]
    return files


def diff_names(workspace, env, *arguments):
    return set(
        split_names(
            run_git(
                workspace,
                ["-c", "diff.autoRefreshIndex=true", "diff", "--name-only", "-z"]
                + ["--no-renames", "--no-ext-diff", "--ignore-submodules=all"]
                + list(arguments),
                env,
            )
        )
    )


# Compared by git: a difference of line endings only (core.autocrlf) is not a change
def list_unstaged_files(workspace, env):
    return diff_names(workspace, env)


def file_digest(path):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()


def state_folder(home, workspace):
    key = os.path.normcase(os.path.realpath(workspace))
    digest = hashlib.sha256(os.fsencode(key)).hexdigest()[:16]
    folder = os.path.join(home, "hooks", digest)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


# For the PRE_COMMANDS / POST_COMMANDS of an approved repository: one file by line
def write_staged_files_list(home, workspace, files):
    path = os.path.join(state_folder(home, workspace), "staged-files.txt")
    # surrogateescape: a file name of Linux can be any bytes, written back as they are
    with open(
        path, "w", encoding="utf-8", errors="surrogateescape", newline="\n"
    ) as file:
        file.write("".join(f"{name}\n" for name in files))
    return path


# The system releases this lock when the process stops, even killed
@contextlib.contextmanager
def exclusive_lock(folder):
    with open(os.path.join(folder, "lock"), "a+b") as file:
        try:
            lock_file(file)
        except OSError:
            raise NativeError(
                "Another MegaLinter hook is running in this repository: try again when it ends"
            ) from None
        yield


def lock_file(file):
    if os.name == "nt":
        # Imported here: these modules exist only on their system
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


# Copy of the files staged with other unstaged changes, while their staged content is linted
class UnstagedBackup:
    def __init__(self, workspace, folder):
        self.workspace = workspace
        self.folder = folder
        self.entries = []

    @classmethod
    def create(cls, workspace, state, names):
        backup = cls(workspace, os.path.join(state, f"unstaged-{time.time_ns()}"))
        os.makedirs(backup.folder, mode=0o700)
        for index, name in enumerate(names):
            path = os.path.join(workspace, name)
            check_plain_path(workspace, name)
            entry = {"name": name, "stored": None, "staged": None}
            if os.path.isfile(path):
                entry["stored"] = str(index)
                shutil.copy2(path, os.path.join(backup.folder, str(index)))
            entry["original"] = file_digest(path)
            backup.entries.append(entry)
        backup.write_manifest()
        return backup

    @classmethod
    def load(cls, workspace, folder):
        backup = cls(workspace, folder)
        manifest = os.path.join(folder, "manifest.json")
        # Without a manifest, the run stopped before changing any file
        if os.path.isfile(manifest):
            with open(manifest, "r", encoding="utf-8") as file:
                backup.entries = json.load(file)
        return backup

    def write_manifest(self):
        path = os.path.join(self.folder, "manifest.json")
        with open(path + ".tmp", "w", encoding="utf-8") as file:
            json.dump(self.entries, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(path + ".tmp", path)

    def path(self, entry):
        return os.path.join(self.workspace, entry["name"])

    def checkout_staged(self, env):
        names = b"".join(os.fsencode(entry["name"]) + b"\0" for entry in self.entries)
        run_git(self.workspace, ["checkout-index", "-f", "-z", "--stdin"], env, names)
        for entry in self.entries:
            entry["staged"] = file_digest(self.path(entry))
        self.write_manifest()

    # Put the unstaged content back. A version written meanwhile (fixed by a linter, or saved
    # in an editor) is kept in the changed folder
    def restore(self):
        failed = []
        for entry in self.entries:
            # A file that can not be written must not prevent putting back the other ones
            try:
                self.restore_entry(entry)
            except OSError as e:
                failed.append(f"- {entry['name']}: {e}")
        if len(failed) > 0:
            raise NativeError(
                "Unable to put back the unstaged changes of these files:\n"
                + "\n".join(failed)
                + f"\nThey are safe in these copies:\n{self.describe_copies()}"
            )
        remove_folder(self.folder)

    def restore_entry(self, entry):
        path = self.path(entry)
        stored = entry["stored"] and os.path.join(self.folder, entry["stored"])
        current = file_digest(path)
        if current == entry["original"]:
            # Same content, but the unstaged change can be the executable bit
            if stored is not None:
                shutil.copystat(stored, path)
            return
        if current is not None and current != entry["staged"]:
            changed = os.path.join(self.changed_folder(), entry["name"])
            os.makedirs(os.path.dirname(changed), exist_ok=True)
            shutil.copy2(path, changed)
        if stored is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copy2(stored, path)
        elif current is not None:
            os.remove(path)

    def describe_copies(self):
        return "\n".join(
            f"- {entry['name']}: {os.path.join(self.folder, entry['stored'])}"
            for entry in self.entries
            if entry["stored"] is not None
        )

    def changed_folder(self):
        return self.folder.replace("unstaged-", "changed-")

    # After a crash, the user can have worked on the files: put back only what is unchanged
    # since then
    def can_restore_after_crash(self):
        return all(
            file_digest(self.path(entry)) in (entry["original"], entry["staged"])
            for entry in self.entries
        )


# Git reports a file reached through a link as deleted: writing it would follow the link.
# When a folder took the place of the file (or a file the place of its folder), git
# checkout-index would delete it, with its untracked content
def check_plain_path(workspace, name):
    path = os.path.join(workspace, name)
    parent = os.path.dirname(name)
    root = os.path.realpath(workspace)
    if os.path.islink(path) or os.path.normcase(
        os.path.realpath(os.path.join(workspace, parent))
    ) != os.path.normcase(os.path.normpath(os.path.join(root, parent))):
        raise NativeError(
            f"{name} is staged as a file, but is now a symbolic link (or in one): stage or "
            "revert this change, then commit again"
        )
    blocking = path if os.path.isdir(path) else None
    while blocking is None and parent != "":
        folder = os.path.join(workspace, parent)
        if os.path.lexists(folder) and not os.path.isdir(folder):
            blocking = folder
        parent = os.path.dirname(parent)
    if blocking is not None:
        raise NativeError(
            f"{name} is staged as a file, but {blocking} took its place: stage or revert "
            "this change, then commit again"
        )


def remove_folder(folder):
    # Copies of read-only files are read-only, which prevents their deletion on Windows
    for root, _folders, names in os.walk(folder):
        for name in names:
            os.chmod(os.path.join(root, name), stat.S_IREAD | stat.S_IWRITE)
    shutil.rmtree(folder)


# Put back what a killed run left aside
def recover(workspace, home):
    state = state_folder(home, workspace)
    with exclusive_lock(state):
        log_recovered(recover_interrupted_run(workspace, state))


def log_recovered(names):
    if len(names) > 0:
        logging.warning(
            "[hook] Unstaged changes of an interrupted run put back: "
            + ", ".join(names)
        )


def recover_interrupted_run(workspace, state):
    recovered = []
    for name in sorted(os.listdir(state)):
        if not name.startswith("unstaged-"):
            continue
        folder = os.path.join(state, name)
        backup = UnstagedBackup.load(workspace, folder)
        if not backup.can_restore_after_crash():
            raise NativeError(
                "A previous hook was interrupted, and the files it was checking changed since "
                f"then. Your unstaged changes are safe in these copies:\n{backup.describe_copies()}\n"
                f"Take what you need from them, then delete the folder {folder}"
            )
        recovered += [entry["name"] for entry in backup.entries]
        backup.restore()
    return recovered


# `git commit <files>` commits a temporary index: what is staged there is not in the index of
# the user after the commit
def is_partial_commit(env):
    return os.path.basename(env.get("GIT_INDEX_FILE", "")).startswith("next-index")


def stage_files(workspace, env, names):
    names = [name for name in names if os.path.isfile(os.path.join(workspace, name))]
    if len(names) > 0:
        run_git(
            workspace,
            ["update-index", "-z", "--stdin"],
            env,
            b"".join(os.fsencode(name) + b"\0" for name in names),
        )


class StagedRunResult:
    def __init__(self, return_code):
        self.return_code = return_code
        self.staged_fixes = []
        self.not_staged_fixes = []
        self.edited = []  # Changed during the run, but not by a linter
        self.discarded = []  # Need a fix, and have unstaged changes
        self.changed_folder = None
        self.is_empty = False


# Call lint(files) on the content of the commit: it returns the return code, and the files
# checked by linters applying their fixes. git_env: environment git gave to the hook
def lint_staged_files(workspace, home, git_env, lint):
    state = state_folder(home, workspace)
    with exclusive_lock(state):
        log_recovered(recover_interrupted_run(workspace, state))
        files = list_staged_files(workspace, git_env)
        if len(files) == 0:
            return None
        unstaged = list_unstaged_files(workspace, git_env)
        partial = [name for name in files if name in unstaged]
        backup = None
        try:
            if len(partial) > 0:
                backup = UnstagedBackup.create(workspace, state, partial)
                backup.checkout_staged(git_env)
            return_code, fixable = lint(files)
            changed = list_unstaged_files(workspace, git_env)
        finally:
            with linter_processes.interruptions_ignored():
                if backup is not None:
                    backup.restore()
        result = StagedRunResult(return_code)
        result.discarded = [name for name in partial if name in changed]
        if backup is not None and os.path.isdir(backup.changed_folder()):
            result.changed_folder = backup.changed_folder()
        complete = [name for name in files if name not in unstaged and name in changed]
        # Only the fixes: the user can have saved unfinished work in an editor meanwhile
        fixed = [name for name in complete if name in fixable]
        result.edited = [name for name in complete if name not in fixable]
        if is_partial_commit(git_env):
            result.not_staged_fixes = fixed
        elif len(fixed) > 0:
            stage_files(workspace, git_env, fixed)
            result.staged_fixes = fixed
            result.is_empty = not is_merging(workspace, git_env) and not diff_names(
                workspace, git_env, "--cached"
            )
        return result


# pre-push receives "<local ref> <local sha> <remote ref> <remote sha>" lines: there is
# nothing to lint without any line, or when branches are only deleted
def has_pushed_commits(push_lines):
    shas = [line.split()[1] for line in push_lines if len(line.split()) == 4]
    return any(set(sha) != {"0"} for sha in shas)
