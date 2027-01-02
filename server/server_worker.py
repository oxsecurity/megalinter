import glob
import logging
import os
import re
import shutil
import tempfile
from typing import List

import git
from megalinter import MegaLinter
from megalinter.remote_fetch import RemoteFetchBlocked
from megalinter.request_url import (
    REFUSED_URL_MESSAGE,
    build_clone_options,
    check_request_url,
    find_refused_field,
)
from megalinter.run import enable_crash_diagnostics
from pygments import lexers
from server.errors import MegalinterServerException
from server.types import AnalysisRequestInput, AnalysisStatus
from server.uploads import (
    DEFAULT_LIFETIME_SECONDS,
    UploadRefused,
    extract_archive,
    keep_upload_after_analysis,
    remove_expired_folders,
    remove_folder,
    remove_git_repositories,
    take_upload,
)

logger = logging.getLogger(__name__)

BARE_REPOSITORY_SETTING = "safe.bareRepository"
WORK_FOLDER_PREFIX = "ct-megalinter-x"
WORK_FOLDER_REGEX = re.compile(WORK_FOLDER_PREFIX + r"[a-z0-9_]{8}")


def processAnalysisRequest(
    request_input: dict,
    request_id: str,
    server_id: str,
):
    # Server mode does not go through megalinter.run.main(), so apply the same
    # crash diagnostics and thread stack size before any linters pool is created
    enable_crash_diagnostics()
    restrict_git_discovery()
    # Left by the jobs whose process has been killed (out of memory...)
    remove_expired_folders(
        tempfile.gettempdir(), WORK_FOLDER_REGEX, DEFAULT_LIFETIME_SECONDS
    )
    analysis = MegaLinterAnalysis()
    try:
        analysis.initialize(
            AnalysisRequestInput.parse_obj(request_input), request_id, server_id
        )
        analysis.initialize_files()
        analysis.process()
    finally:
        # The results are already sent by the reporters
        if analysis.work_folder:
            remove_folder(analysis.work_folder)
    return analysis.__dict__


# For the git commands of MegaLinter and of the linters: a repository is found by its .git,
# in the analyzed folder or below. Not in the parents of the analyzed folder, nor in a
# folder of the analyzed files laid out as a bare repository
def restrict_git_discovery():
    if BARE_REPOSITORY_SETTING in os.environ.values():
        return
    os.environ["GIT_CEILING_DIRECTORIES"] = tempfile.gettempdir()
    # Added to the settings the server can already give this way
    index = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    os.environ[f"GIT_CONFIG_KEY_{index}"] = BARE_REPOSITORY_SETTING
    os.environ[f"GIT_CONFIG_VALUE_{index}"] = "explicit"
    os.environ["GIT_CONFIG_COUNT"] = str(index + 1)


# Analysis processor class
class MegaLinterAnalysis:
    id: str | None = None
    server_id: str | None = None
    status: AnalysisStatus | None = None
    repository: str | None = None
    snippet_language: str | None = None
    workspace: str | None = None
    work_folder: str | None = None
    web_hook_url: str | None = None
    results: List = []

    # Initialize analysis request and assign an unique Id
    def initialize(self, request_input: AnalysisRequestInput, request_id, server_id):
        self.id = request_id
        self.server_id = server_id
        self.status = AnalysisStatus.NEW
        self.request_input = request_input
        # Already checked by the API, but a request can also be added to the queue directly
        refused_field = find_refused_field(request_input)
        if refused_field:
            raise self.build_refused_url_error(refused_field)
        if request_input.webHookUrl:
            self.web_hook_url = request_input.webHookUrl
        logger.info(f"Analysis request {self.id} has been initialized")

    def build_refused_url_error(self, field):
        err = MegalinterServerException(
            f"{field} {REFUSED_URL_MESSAGE}",
            "requestUrlRefused",
            self.id,
            {"field": field},
        )
        err.send_redis_message()
        return err

    # Initialize files for analysis
    def initialize_files(self):
        # Clone repo from provided url
        if self.request_input.repositoryUrl:
            self.init_from_repository()
            return
        # Use uploaded files
        elif self.request_input.fileUploadId:
            self.init_from_file_upload(self.request_input.fileUploadId)
            return
        # Detect language and create temporary workspace with file
        elif self.request_input.snippet:
            self.init_from_snippet()
            return
        # Nothing to create a request !
        err = MegalinterServerException(
            "Unable to initialize files for analysis",
            "missingAnalysisType",
            self.id,
            {"request_input": self.request_input},
        )
        err.send_redis_message()
        raise err

    # Init by cloning a remote repository
    def init_from_repository(self):
        repository_url = self.request_input.repositoryUrl
        try:
            addresses = check_request_url(repository_url)
        except RemoteFetchBlocked as e:
            logger.warning(f"repositoryUrl refused: {e}")
            raise self.build_refused_url_error("repositoryUrl") from e
        temp_dir = self.create_temp_dir()
        try:
            git.Repo.clone_from(
                repository_url,
                temp_dir,
                multi_options=build_clone_options(repository_url, addresses),
                # GitPython refuses -c by default: these options are not chosen by the caller
                allow_unsafe_options=True,
            )
        except Exception as e:
            err = MegalinterServerException(
                f"Unable to clone repository {self.request_input.repositoryUrl}",
                "gitCloneError",
                self.id,
                {"error": str(e)},
            )
            err.send_redis_message()
            raise err
        logger.info(f"Cloned {self.request_input.repositoryUrl} in temp dir {temp_dir}")
        self.workspace = temp_dir
        self.repository = self.request_input.repositoryUrl

    # Init by getting uploaded file(s)
    def init_from_file_upload(self, file_upload_id):
        temp_dir = self.create_temp_dir()
        upload_dir = take_upload(file_upload_id)
        if upload_dir:
            try:
                self.copy_upload(upload_dir, temp_dir)
            finally:
                # Before the linters run: they could read the files of other uploads
                if not keep_upload_after_analysis():
                    remove_folder(upload_dir)
            logger.info(f"Copied uploaded files from {self.id} in temp dir {temp_dir}")
            removed = remove_git_repositories(temp_dir)
            logger.info(
                f"Uploaded files are not analyzed as a git repository ({removed} git "
                "folder(s) ignored): .gitignore files and VALIDATE_ALL_CODEBASE: false "
                "have no effect, all the files are analyzed"
            )
            self.workspace = temp_dir
            self.repository = self.request_input.repositoryUrl
        else:
            err = MegalinterServerException(
                "Unable to load uploaded files for analysis",
                "uploadedFileNotFound",
                self.id,
                {"file_upload_id": file_upload_id},
            )
            err.send_redis_message()
            raise err

    def copy_upload(self, upload_dir, temp_dir):
        zip_files = glob.glob(upload_dir + "/*.zip")
        if len(zip_files) != 1:
            # No zip file
            shutil.copytree(upload_dir, temp_dir, dirs_exist_ok=True)
            # copytree also copies the date of the upload: an old one would let another job
            # remove this folder during the analysis
            os.utime(temp_dir)
            return
        # Unique zip file
        try:
            extract_archive(zip_files[0], temp_dir)
        except UploadRefused as e:
            err = MegalinterServerException(
                f"The uploaded archive is refused: {e}",
                "uploadedArchiveRefused",
                self.id,
                {"error": str(e)},
            )
            err.send_redis_message()
            raise err from e

    # Init from user snippet
    def init_from_snippet(self):
        # Not its content: the logs are kept after the analysis
        logger.info(f"Input snippet: {len(self.request_input.snippet)} characters")
        if self.request_input.snippetExtension:
            snippet_file_name = "snippet" + self.request_input.snippetExtension
        elif self.request_input.snippetLanguage:
            snippet_file_name = self.get_language_extension()
        else:
            snippet_file_name = self.guess_snippet_filename()
        logger.info(f"Snippet file name: {snippet_file_name}")
        temp_dir = self.create_temp_dir()
        snippet_file = os.path.join(temp_dir, snippet_file_name)
        with open(snippet_file, "w", encoding="utf-8") as file:
            file.write(self.request_input.snippet)
        self.workspace = temp_dir

    # Get extension from language
    def get_language_extension(self):
        languageId = self.request_input.snippetLanguage
        all_code_lexers = lexers.get_all_lexers()
        code_lexer_name = None
        code_lexer_filenames = None
        for name, aliases, filenames, _mimetypes in all_code_lexers:
            if name == languageId or name in aliases:
                code_lexer_name = name
                code_lexer_filenames = filenames
                break
        if code_lexer_name is None:
            err = MegalinterServerException(
                "Unable to find pygments language for " + languageId,
                "snippetUnknownLanguage",
                self.id,
                {"snippet": self.request_input.snippet, "snippetLanguage": languageId},
            )
            err.send_redis_message()
            raise err
        logger.info(f"Identified snippet language: {code_lexer_name}")
        # Build file name
        if len(code_lexer_filenames) > 0:
            if "*." in code_lexer_filenames[0]:
                snippet_file_name = "snippet" + code_lexer_filenames[0].replace("*", "")
            else:
                snippet_file_name = code_lexer_filenames[0]
        else:
            err = MegalinterServerException(
                f"Unable build file from {code_lexer_name} snippet",
                "snippetBuildError",
                self.id,
                {"snippet": self.request_input.snippet},
            )
            err.send_redis_message()
            raise err
        return snippet_file_name

    # Guess language using pygments
    def guess_snippet_filename(self):
        code_lexer = lexers.guess_lexer(self.request_input.snippet)
        if not code_lexer:
            err = MegalinterServerException(
                "Unable to detect language from snippet",
                "snippetGuessError",
                self.id,
                {"snippet": self.request_input.snippet},
            )
            err.send_redis_message()
            raise err
        self.snippet_language = code_lexer.name
        logger.info(f"Guessed snipped language: {self.snippet_language}")
        # Build file name
        if len(code_lexer.filenames) > 0:
            if "*." in code_lexer.filenames[0]:
                snippet_file_name = "snippet" + code_lexer.filenames[0].replace("*", "")
            else:
                snippet_file_name = code_lexer.filenames[0]
        else:
            err = MegalinterServerException(
                f"Unable build file from {code_lexer.name} snippet",
                "snippetBuildError",
                self.id,
                {"snippet": self.request_input.snippet},
            )
            err.send_redis_message()
            raise err
        return snippet_file_name

    # Run MegaLinter
    def process(self):
        megalinter_params = {
            "cli": False,
            "request_id": self.id,
            "workspace": self.workspace,
            "SARIF_REPORTER": "true",
            # Always defined, so that the configuration of the repository can not set it
            "WEBHOOK_REPORTER_URL_FROM_REQUEST": (
                "true" if self.web_hook_url else "false"
            ),
        }
        if self.web_hook_url:
            megalinter_params["WEBHOOK_REPORTER"] = "true"
            megalinter_params["WEBHOOK_REPORTER_URL"] = self.web_hook_url
        mega_linter = MegaLinter.Megalinter(megalinter_params)
        self.change_status(AnalysisStatus.IN_PROGRESS)
        mega_linter.run()
        for linters in mega_linter.linters:
            for reporter in linters.reporters:
                if reporter.name == "WEBHOOK_REPORTER" and reporter.web_hook_data:
                    self.results.append(reporter.web_hook_data)
        self.change_status(AnalysisStatus.COMPLETE)
        del mega_linter

    # Create uniform temp directories
    def create_temp_dir(self):
        self.work_folder = tempfile.mkdtemp(prefix=WORK_FOLDER_PREFIX)
        return self.work_folder

    # Change status of analysis request
    def change_status(self, status: AnalysisStatus):
        self.status = status
        logger.info(f"Analysis request {self.id} status change: {status}")
        self.save()

    def save(self):
        logger.debug("Saved state " + str(self.__dict__))
