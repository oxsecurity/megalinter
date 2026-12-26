# Comments on the merge requests of GitLab, Azure Repos and Bitbucket, and the LLM providers:
# fake servers on the runner keep the comments, as the real ones do
import http.server
import json
import random
import re
import string
import threading
from urllib.parse import unquote, urlsplit

from common import FAIL
from reporters import (
    HOST,
    HTTP_PORT,
    create_certificate,
    docker_gateway,
    docker_lint,
    start,
)

BASE = f"http://{HOST}:{HTTP_PORT}"
BITBUCKET_HOST = "api.bitbucket.org"
# Number of the merge request, and the one of another merge request of the same project
NUMBER, OTHER_NUMBER = "7", "430"
SECRET = "e2e-fake-forge"
SUGGESTION = "E2E-LLM-SUGGESTION"
MARKER = "<!-- megalinter:"
RUFF_ONLY = ["PYTHON_RUFF"]


class Forge:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self, refuse=False):
        with self.lock:
            self.refuse = refuse
            self.comments = {}
            self.requests = []
            self.next_id = 1

    def add(self, number, body):
        comment = {"id": self.next_id, "number": number, "body": body, "updates": 0}
        self.next_id += 1
        self.comments[comment["id"]] = comment
        return comment

    def of(self, number):
        return [item for item in self.comments.values() if item["number"] == number]


FORGE = Forge()


class ForgeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def answer(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size).decode("utf-8", "replace")
        path = unquote(urlsplit(self.path).path)
        with FORGE.lock:
            FORGE.requests.append((self.command, path, body))
            if FORGE.refuse:
                code, payload = 403, {"message": "e2e refused"}
            else:
                data = json.loads(body) if body.startswith("{") else {}
                code, payload = route(self.command, path, data)
        self.answer(code, payload)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_request


def route(method, path, data):
    for prefix, answer in ROUTES.items():
        if path.startswith(prefix):
            return answer(method, path.removeprefix(prefix), data)
    return 404, {"message": f"unknown path {path}"}


def gitlab(method, path, data):
    if path == "/projects/12":
        return 200, {"id": 12, "name": "e2e"}
    found = re.fullmatch(r"/projects/12/merge_requests/(\d+)(/notes(?:/(\d+))?)?", path)
    if not found or found[1] not in (NUMBER, OTHER_NUMBER):
        return 404, {"message": "404 Not found"}
    number, notes, note_id = found.groups()
    if not notes:
        merge_request = {"id": 9000 + int(number), "iid": int(number), "project_id": 12}
        return 200, {**merge_request, "state": "opened", "labels": []}
    if method == "GET":
        return 200, [{"id": c["id"], "body": c["body"]} for c in FORGE.of(number)]
    if method == "POST":
        return 201, {"id": FORGE.add(number, data["body"])["id"], "body": data["body"]}
    return update(note_id, data["body"])


def update(comment_id, body):
    comment = FORGE.comments[int(comment_id)]
    comment.update(body=body, updates=comment["updates"] + 1)
    return 200, {"id": comment["id"]}


def azure(method, path, data):
    if path.endswith("/_apis/git/repositories/My Repo"):
        return 200, {"id": "e2e-repository"}
    found = re.fullmatch(
        r"/My Project/_apis/git/repositories/e2e-repository/pullRequests/(\d+)/threads"
        r"(?:/(\d+)(/comments/\d+)?)?",
        path,
    )
    if not found:
        return 404, {"message": f"unknown path {path}"}
    number, thread_id, comment_path = found.groups()
    if method == "GET":
        threads = [
            {"id": c["id"], "comments": [{"id": 1, "content": c["body"]}]}
            for c in FORGE.of(number)
        ]
        # A thread of the server itself has no text
        return 200, {"value": [{"id": 999, "comments": [{"id": 1}]}, *threads]}
    if method == "POST":
        return 200, {"id": FORGE.add(number, data["comments"][0]["content"])["id"]}
    if method == "DELETE" and comment_path:
        del FORGE.comments[int(thread_id)]
    return 200, {}


def bitbucket(method, path, data):
    found = re.fullmatch(
        r"/repositories/org/repo/pullrequests/(\d+)(/comments(?:/(\d+))?)?", path
    )
    if not found:
        return 404, {"message": f"unknown path {path}"}
    number, comments, comment_id = found.groups()
    if not comments:
        return 200, {"state": "OPEN"}
    if method == "GET":
        values = [
            {"id": c["id"], "content": {"raw": c["body"]}} for c in FORGE.of(number)
        ]
        return 200, {"values": values}
    if method == "POST":
        return 201, {"id": FORGE.add(number, data["content"]["raw"])["id"]}
    return update(comment_id, data["content"]["raw"])


def llm(_method, path, _data):
    if path.endswith("/messages"):
        return 200, {"content": [{"type": "text", "text": SUGGESTION}]}
    if path.endswith(":generateContent"):
        return 200, {"candidates": [{"content": {"parts": [{"text": SUGGESTION}]}}]}
    if path.endswith("/api/generate"):
        return 200, {"response": SUGGESTION, "done": True}
    if path.endswith("/chat/completions"):
        return 200, {"choices": [{"index": 0, "message": {"content": SUGGESTION}}]}
    return 404, {"message": f"unknown path {path}"}


ROUTES = {
    "/gitlab/api/v4": gitlab,
    "/azure": azure,
    "/2.0": bitbucket,
    "/llm": llm,
}
FORGES = {
    "GITLAB": {
        "GITLAB_CI": "true",
        "CI_SERVER_URL": f"{BASE}/gitlab",
        "CI_PROJECT_ID": "12",
        "CI_PROJECT_NAME": "e2e",
        "CI_JOB_NAME": "megalinter",
        "CI_JOB_URL": f"{BASE}/gitlab/job",
        "CI_PIPELINE_SOURCE": "merge_request_event",
        # Unique on the server: here, the number of another merge request of the project
        "CI_MERGE_REQUEST_ID": OTHER_NUMBER,
        "CI_MERGE_REQUEST_IID": NUMBER,
        "GITLAB_ACCESS_TOKEN_MEGALINTER": SECRET,
    },
    "AZURE": {
        "TF_BUILD": "True",
        "SYSTEM_COLLECTIONURI": f"{BASE}/azure/",
        "SYSTEM_TEAMPROJECT": "My Project",
        "SYSTEM_PULLREQUEST_PULLREQUESTID": NUMBER,
        "SYSTEM_PULLREQUEST_SOURCEREPOSITORYURI": f"{BASE}/azure/My%20Project/_git/My%20Repo",
        "BUILD_REPOSITORY_ID": "wrong-repository",
        "BUILD_BUILDID": "1",
        "SYSTEM_ACCESSTOKEN": SECRET,
    },
    "BITBUCKET": {
        "BITBUCKET_REPO_FULL_NAME": "org/repo",
        "BITBUCKET_REPO_SLUG": "repo",
        "BITBUCKET_PR_ID": NUMBER,
        "BITBUCKET_BUILD_NUMBER": "1",
        "BITBUCKET_STEP_UUID": "{e2e}",
        "BITBUCKET_GIT_HTTP_ORIGIN": "https://bitbucket.org/org/repo",
        "BITBUCKET_REPO_ACCESS_TOKEN": SECRET,
    },
}
LLM_PROVIDERS = {
    "anthropic": ("ANTHROPIC", ""),
    "google": ("GOOGLE", ""),
    "ollama": ("OLLAMA", ""),
    "mistral": ("MISTRAL", "/v1"),
    "deepseek": ("DEEPSEEK", "/v1"),
    "grok": ("GROK", "/v1"),
    "orcarouter": ("ORCAROUTER", "/v1"),
}


def run(context):
    if context.pull("pull-candidate", context.megalinter).code != 0:
        return
    tls, bundle = create_certificate(context, (HOST, BITBUCKET_HOST))
    start(ForgeHandler, HTTP_PORT)
    start(ForgeHandler, 443, tls, docker_gateway(context))

    # DEBUG displays the most: a token must not be there either
    def lint(name, variables, linters=RUFF_ONLY, **options):
        return docker_lint(
            context,
            name,
            {**variables, "LOG_LEVEL": "DEBUG"},
            bundle,
            (BITBUCKET_HOST,),
            linters,
            **options,
        )[1]

    for name, variables in FORGES.items():
        try:
            comments(context, name, variables, lint)
        except Exception as error:
            context.record(f"{name}-ERROR", FAIL, repr(error))
    gitlab_fork(context, lint)
    llm_providers(context, lint)
    llm_secrets(context, lint)


# The pipeline of a fork runs in the fork, and the merge request is in the main project
def gitlab_fork(context, lint):
    FORGE.reset()
    projects = {"CI_PROJECT_ID": "99", "CI_MERGE_REQUEST_PROJECT_ID": "12"}
    result = lint("gitlab-fork", FORGES["GITLAB"] | projects)
    numbers = [item["number"] for item in FORGE.comments.values()]
    context.check(
        "GITLAB-FORK",
        numbers == [NUMBER],
        f"comments on {numbers}, {NUMBER} expected; "
        f"{result.excerpt('(?i)gitlab comment', 2)}",
    )


def comments(context, name, variables, lint):
    FORGE.reset()
    first = lint(f"{name.lower()}-first", variables)
    posted = [item for item in FORGE.comments.values() if MARKER in item["body"]]
    pattern = f"(?i){name} comment"
    context.check(
        f"{name}-COMMENT",
        len(posted) == 1
        and posted[0]["number"] == NUMBER
        and "ruff" in posted[0]["body"],
        f"comments on {[item['number'] for item in posted]}, {NUMBER} expected; "
        f"{first.excerpt(pattern, 3)}",
    )
    # The comment of a person must stay, and the one of MegaLinter must not be repeated
    FORGE.add(NUMBER, "LGTM")
    before = {item["id"]: item["updates"] for item in posted}
    second = lint(f"{name.lower()}-second", variables)
    bodies = [item["body"] for item in FORGE.of(NUMBER)]
    again = [item for item in FORGE.of(NUMBER) if MARKER in item["body"]]
    context.check(
        f"{name}-COMMENT-UPDATED",
        len(again) == 1
        and before.get(again[0]["id"]) != again[0]["updates"]
        and "LGTM" in bodies,
        f"{len(again)} comment(s) of MegaLinter after two runs, "
        f"{second.excerpt(pattern, 2)}",
    )
    FORGE.reset(refuse=True)
    refused = lint(f"{name.lower()}-refused", variables)
    context.check(
        f"{name}-REFUSED",
        refused.code == first.code and "Traceback (most recent" not in refused.log,
        f"exit code {refused.code} when the server refuses, {first.code} otherwise; "
        f"{refused.excerpt(pattern, 2)}",
    )
    leaked = sum(SECRET in result.log for result in (first, second, refused))
    context.check(f"{name}-NO-TOKEN-IN-LOG", leaked == 0, f"in {leaked} logs of 3")


def llm_providers(context, lint):
    for name, (prefix, version) in LLM_PROVIDERS.items():
        FORGE.reset()
        result = lint(
            f"llm-{name}",
            {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": name,
                f"{prefix}_API_KEY": SECRET,
                f"{prefix}_BASE_URL": f"{BASE}/llm{version}",
            },
        )
        asked = [
            body for _method, _path, body in FORGE.requests if "missing_name" in body
        ]
        context.check(
            f"LLM-{name.upper()}",
            len(asked) > 0 and SUGGESTION in result.log and SECRET not in result.log,
            f"{len(FORGE.requests)} requests, answer displayed: {SUGGESTION in result.log}; "
            f"{result.excerpt('(?i)llm', 3)}",
        )


# A formatter displays the lines it wants to change, with the secrets they contain. Its
# problems are warnings, not sent by default
def llm_secrets(context, lint):
    FORGE.reset()
    # Only the shape of a GitHub token, never the same: nothing to report in this repository
    token = "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))
    lint(
        "llm-secrets",
        {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_ADVISOR_LEVEL": "WARNING",
            "LLM_PROVIDER": "mistral",
            "MISTRAL_API_KEY": SECRET,
            "MISTRAL_BASE_URL": f"{BASE}/llm/v1",
        },
        ["PYTHON_BLACK"],
        files={"src/app.py": f"token = '{token}'\n"},
    )
    asked = [body for _method, _path, body in FORGE.requests if "token = " in body]
    context.check(
        "LLM-NO-SECRET",
        len(asked) > 0 and not any(token in body for body in asked),
        f"{len(asked)} requests with the line, "
        f"{sum(token in body for body in asked)} with the token",
    )
