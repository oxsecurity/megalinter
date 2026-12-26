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
# Built in git: exists in every repository
GIT_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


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
                and self.are_fixes_requested()
            ):
                self.push_fixes(updated_files)
        else:
            logging.info(
                "[Updated Sources Reporter] No source file has been formatted or fixed"
            )

    def are_fixes_requested(self):
        # Each linter has already read APPLY_FIXES, whatever its format
        if any(linter.apply_fixes is True for linter in self.master.active_linters):
            return True
        # With "all" or a list, files updated by something else than a fixer
        # (ex: POST_COMMANDS) are pushed too
        apply_fixes = config.get(self.master.request_id, "APPLY_FIXES", "none")
        return isinstance(apply_fixes, list) or str(apply_fixes).lower() == "all"

    def push_fixes(self, updated_files):
        if self.master.fail_if_updated_sources is True:
            logging.info(
                "[Updated Sources Reporter] Fixes are not pushed, because "
                "FAIL_IF_UPDATED_SOURCES is true"
            )
            return
        # The source branch is in the fork, but origin is the target repository
        is_fork = config.get(self.master.request_id, "SYSTEM_PULLREQUEST_ISFORK", "")
        if str(is_fork).lower() == "true":
            logging.warning(
                utils.yellow(
                    "⚠️ [Updated Sources Reporter] Fixes are not pushed, because the "
                    "pull request comes from a fork"
                )
            )
            return
        # Without baseline, files updated before the run can not be recognized
        files_to_push = (
            self.master.updated_sources_files
            if self.master.updated_sources_baseline is not None
            else updated_files
        )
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
        repo.config_writer().set_value("user", "name", "MegaLinter").release()
        repo.config_writer().set_value("user", "email", "contact@ox.security").release()
        checked_out_commit = repo.head.commit
        source_commit = self.get_merged_source_commit(checked_out_commit)
        self.commit_files(repo, files_to_push)
        try:
            commit_to_push = "HEAD"
            if source_commit is not None:
                self.fetch_source_commit(repo, source_commit, remote_branch)
                tree, conflicts = self.merge_fixes(
                    repo, source_commit, checked_out_commit.hexsha
                )
                if len(conflicts) > 0:
                    self.undo_commit(repo, checked_out_commit.hexsha, files_to_push)
                    logging.warning(
                        utils.yellow(
                            "⚠️ [Updated Sources Reporter] Fixes not pushed, because "
                            "they apply to changes of the target branch: "
                            + ", ".join(conflicts)
                        )
                    )
                    files_to_push = [
                        file for file in files_to_push if file not in conflicts
                    ]
                    if len(files_to_push) == 0:
                        return False
                    self.commit_files(repo, files_to_push)
                    tree, conflicts = self.merge_fixes(
                        repo, source_commit, checked_out_commit.hexsha
                    )
                if len(conflicts) > 0:
                    self.undo_commit(repo, checked_out_commit.hexsha, files_to_push)
                    logging.warning(
                        utils.yellow(
                            "⚠️ [Updated Sources Reporter] Fixes not pushed, because "
                            "they can not be applied to the source branch: "
                            + ", ".join(conflicts)
                        )
                    )
                    return False
                # An empty commit would start the pipeline again, endlessly
                if tree == repo.git.rev_parse(f"{source_commit}^{{tree}}"):
                    self.undo_commit(repo, checked_out_commit.hexsha, files_to_push)
                    logging.info(
                        "[Updated Sources Reporter] Nothing to push: the source branch "
                        "does not need these fixes"
                    )
                    return False
                commit_to_push = repo.git.commit_tree(
                    tree, "-p", source_commit, "-m", FIXES_COMMIT_MESSAGE
                )
            repo.git.push("origin", f"{commit_to_push}:{remote_branch}")
        except git.GitCommandError:
            self.undo_commit(repo, checked_out_commit.hexsha, files_to_push)
            raise
        return True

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
        # Applies the fixes to the source commit without touching the workspace
        # Without the detection of renames, a file renamed by the target branch is in
        # conflict under its name in the workspace, so its fixes can be left out.
        # Without the .gitattributes, merge=union can not hide a conflict by adding
        # the lines of the target branch
        status, output, error = repo.git(c="merge.renames=false").merge_tree(
            "--write-tree",
            "-z",
            "--name-only",
            "--no-messages",
            f"--merge-base={checked_out_commit}",
            source_commit,
            "HEAD",
            env={"GIT_ATTR_SOURCE": GIT_EMPTY_TREE},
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

    def undo_commit(self, repo, previous_commit, files):
        # Gives the fixes back as uncommitted changes, so that a next step of the
        # pipeline can still see and commit them
        repo.git.reset("--soft", previous_commit)
        self.run_git_on_files(repo, files, "reset", "--quiet")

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
