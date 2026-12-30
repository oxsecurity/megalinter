#!/usr/bin/env python3
"""
Updated Repository reporter
Creates a folder containing only files updated by the linters
"""

import logging
import os
import shutil
import tempfile

import git
from megalinter import Reporter, config, utils

FIXES_COMMIT_MESSAGE = "[MegaLinter] Apply linters fixes"
# First version with the option --merge-base of git merge-tree
GIT_MERGE_BASE_VERSION = (2, 40)


class UpdatedSourcesReporter(Reporter):
    name = "UPDATED_SOURCES"
    scope = "mega-linter"

    def __init__(self, params=None):
        # Activate update repository reporter by default
        self.is_active = True
        super().__init__(params)

    def manage_activation(self):
        if not utils.can_write_report_files(self.master):
            self.is_active = False
        elif (
            config.get(self.master.request_id, "UPDATED_SOURCES_REPORTER", "true")
            != "true"
        ):
            self.is_active = False

    def produce_report(self):
        logging.debug("Start updated Sources Reporter")
        # Copy updated files in report folder
        updated_files = utils.list_updated_files(self.master.github_workspace)
        logging.debug("Updated files :\n" + "\n -".join(updated_files))
        updated_dir = config.get(
            self.master.request_id, "UPDATED_SOURCES_REPORTER_DIR", "updated_sources"
        )
        updated_sources_dir = f"{self.report_folder}{os.path.sep}{updated_dir}"
        for updated_file in updated_files:
            updated_file_clean = utils.normalize_log_string(updated_file)
            if (
                os.path.basename(updated_file_clean)
                in utils.UPDATED_SOURCES_IGNORED_FILES
            ):
                continue
            source_file = utils.REPO_HOME_DEFAULT + os.path.sep + updated_file
            if not os.path.isfile(source_file):
                source_file = updated_file
            target_file = f"{updated_sources_dir}{os.path.sep}{updated_file_clean}"
            os.makedirs(os.path.dirname(target_file), exist_ok=True)
            try:
                shutil.copy(source_file, target_file)
                logging.debug(f"Copied {source_file} to {target_file}")
            except FileNotFoundError as copy_err:
                logging.warning(
                    f"[Updated Sources Reporter] Unable to copy {source_file} to {target_file} ({str(copy_err)})"
                )
        # Log
        if len(updated_files) > 0:
            logging.info(
                f"[Updated Sources Reporter] copied {str(len(updated_files))} fixed source files"
                f" in folder {updated_sources_dir}."
            )

            if (
                not config.exists(self.master.request_id, "GITHUB_REPOSITORY")
                and self.master.are_fixes_requested()
            ):
                self.push_fixes()
        else:
            logging.info(
                "[Updated Sources Reporter] No source file has been formatted or fixed"
            )

    def push_fixes(self):
        if self.master.fail_if_updated_sources is True:
            logging.info(
                "[Updated Sources Reporter] Fixes are not pushed, because "
                "FAIL_IF_UPDATED_SOURCES is true"
            )
            return
        # The source branch is in the fork, but origin is the target repository
        is_fork = config.get(self.master.request_id, "SYSTEM_PULLREQUEST_ISFORK", "")
        if str(is_fork).lower() == "true":
            self.log_not_pushed("the pull request comes from a fork")
            return
        files_to_push = self.master.updated_sources_files
        if len(files_to_push) == 0:
            logging.info(
                "[Updated Sources Reporter] Nothing to push: the updated files were "
                "already updated before the run of the linters"
            )
            return
        remote_branch = config.get(
            self.master.request_id, "BITBUCKET_BRANCH", ""
        ) or config.get(self.master.request_id, "SYSTEM_PULLREQUEST_SOURCEBRANCH", "")
        if remote_branch == "":
            logging.warning(
                utils.yellow(
                    "⚠️ [Updated Sources Reporter] Failed to retrieve git source branch"
                )
            )
            return
        try:
            with git.Repo(os.path.realpath(self.master.github_workspace)) as repo:
                is_pushed = self.commit_and_push(repo, files_to_push, remote_branch)
        except git.GitCommandError as git_err:
            logging.error(
                utils.red(
                    "❌ [Updated Sources Reporter] Failed to git push auto fixes: "
                    + str(git_err.stderr)
                )
            )
            logging.warning(
                utils.yellow(
                    "⚠️ [Updated Sources Reporter] Download fixed source files from artifacts "
                    "then copy-paste into your repo to apply linters updates"
                )
            )
        else:
            if is_pushed:
                logging.info(
                    "[Updated Sources Reporter] Fixed source files have automatically "
                    "been pushed to the source branch"
                )

    def commit_and_push(self, repo, files_to_push, remote_branch):
        if self.is_default_branch(repo, remote_branch):
            self.log_not_pushed(
                f"{remote_branch} is a default branch: open a pull request to get "
                "them pushed to its branch"
            )
            return False
        checked_out_commit = repo.head.commit
        source_commit = self.get_merged_source_commit(checked_out_commit)
        if source_commit is not None and repo.git.version_info < GIT_MERGE_BASE_VERSION:
            self.log_not_pushed("git 2.40 or later is required in a pull request")
            return False
        repo.config_writer().set_value("user", "name", "MegaLinter").release()
        repo.config_writer().set_value("user", "email", "contact@ox.security").release()
        with tempfile.TemporaryDirectory() as backup_dir:
            index_backup = shutil.copy2(repo.index.path, backup_dir)
            try:
                self.commit_files(repo, files_to_push)
                commit_to_push = "HEAD"
                if source_commit is not None:
                    self.fetch_source_commit(repo, source_commit, remote_branch)
                    commit_to_push = self.move_fixes_to_source_commit(
                        repo, files_to_push, source_commit, index_backup
                    )
                    if commit_to_push is None:
                        self.undo_commit(repo, checked_out_commit, index_backup)
                        return False
                repo.git.push("origin", f"{commit_to_push}:{remote_branch}")
            except git.GitCommandError:
                self.undo_commit(repo, checked_out_commit, index_backup)
                raise
        if source_commit is not None:
            logging.info(
                "[Updated Sources Reporter] The checked out commit is a merge with the "
                f"target branch: fetch {remote_branch} before pushing to it in a next step"
            )
        return True

    def is_default_branch(self, repo, remote_branch):
        branch = remote_branch.removeprefix("refs/heads/")
        default_branch = config.get(self.master.request_id, "DEFAULT_BRANCH", "HEAD")
        if branch in ["main", "master", default_branch]:
            return True
        # The CI variables do not tell the name of the default branch
        remote_head = repo.git.ls_remote("--symref", "origin", "HEAD")
        return f"ref: refs/heads/{branch}\tHEAD" in remote_head.splitlines()

    def move_fixes_to_source_commit(
        self, repo, files_to_push, source_commit, index_backup
    ):
        checked_out_commit = repo.head.commit.parents[0]
        tree, conflicts = self.merge_fixes(repo, source_commit, checked_out_commit)
        if len(conflicts) > 0:
            self.log_not_pushed(
                "they apply to changes of the target branch: " + ", ".join(conflicts)
            )
            files_to_push = [file for file in files_to_push if file not in conflicts]
            if len(files_to_push) == 0:
                return None
            self.undo_commit(repo, checked_out_commit, index_backup)
            self.commit_files(repo, files_to_push)
            tree, conflicts = self.merge_fixes(repo, source_commit, checked_out_commit)
        if len(conflicts) > 0:
            self.log_not_pushed(
                "they can not be applied to the source branch: " + ", ".join(conflicts)
            )
            return None
        # An empty commit would start the pipeline again, endlessly
        if tree == repo.git.rev_parse(f"{source_commit}^{{tree}}"):
            logging.info(
                "[Updated Sources Reporter] Nothing to push: the source branch "
                "does not need these fixes"
            )
            return None
        return repo.git.commit_tree(
            tree, "-p", source_commit, "-m", FIXES_COMMIT_MESSAGE
        )

    def log_not_pushed(self, reason):
        logging.warning(
            utils.yellow(
                f"⚠️ [Updated Sources Reporter] Fixes are not pushed, because {reason}"
            )
        )

    def get_merged_source_commit(self, checked_out_commit):
        # Azure Pipelines and Bitbucket check out a merge of the source and target
        # branches of the pull request: pushing a commit made on top of it would
        # bring the changes of the target branch into the source branch
        source_commit = config.get(
            self.master.request_id, "BITBUCKET_COMMIT", ""
        ) or config.get(self.master.request_id, "SYSTEM_PULLREQUEST_SOURCECOMMITID", "")
        parents = [parent.hexsha for parent in checked_out_commit.parents]
        if source_commit != "" and len(parents) > 1:
            for parent in parents:
                # BITBUCKET_COMMIT is a short hash in pull request pipelines
                if parent.startswith(source_commit):
                    return parent
        return None

    def fetch_source_commit(self, repo, source_commit, remote_branch):
        try:
            repo.git.cat_file("-e", source_commit)
        except git.GitCommandError:
            # Shallow clone containing only the merge commit
            repo.git.fetch("--depth=1", "origin", remote_branch)

    def merge_fixes(self, repo, source_commit, checked_out_commit):
        # Applies the fixes to the source commit without touching the workspace.
        # Without the detection of renames, a file renamed by the target branch is in
        # conflict under its name in the workspace, so its fixes can be left out.
        # The merge=union of .gitattributes would hide a conflict by adding the lines
        # of the target branch: it is replaced by a normal merge
        status, output, error = repo.git(
            c=[
                "merge.renames=false",
                "merge.union.driver=git merge-file %A %O %B",
            ]
        ).merge_tree(
            "--write-tree",
            "-z",
            "--name-only",
            "--no-messages",
            f"--merge-base={checked_out_commit}",
            source_commit,
            "HEAD",
            with_extended_output=True,
            with_exceptions=False,
        )
        # 1 means that some files are in conflict
        if status not in [0, 1]:
            raise git.GitCommandError("git merge-tree", status, error)
        tree, *conflicts = output.rstrip("\0").split("\0")
        return tree, conflicts

    def commit_files(self, repo, files):
        self.run_git_on_files(repo, files, "commit", "-m", FIXES_COMMIT_MESSAGE)

    def undo_commit(self, repo, previous_commit, index_backup):
        # Gives the fixes back as uncommitted changes, so that a next step of the
        # pipeline can still see and commit them. The index is restored as it was, to
        # keep the files staged before the run
        repo.git.reset("--soft", previous_commit)
        shutil.copy2(index_backup, repo.index.path)

    def run_git_on_files(self, repo, files, command, *args):
        # The files are sent through stdin: thousands of them would exceed the
        # maximum length of a command line
        with tempfile.TemporaryFile() as files_list:
            files_list.write("\0".join(files).encode("utf-8", "surrogateescape"))
            files_list.seek(0)
            getattr(repo.git(literal_pathspecs=True), command)(
                *args,
                pathspec_from_file="-",
                pathspec_file_nul=True,
                istream=files_list,
            )
