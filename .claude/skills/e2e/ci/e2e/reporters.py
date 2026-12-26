# Reporters and LLM Advisor sending data outside: fake endpoints on the runner record what they
# receive. Then the real services, when the user provided their variables (E2E_SERVICES)
import http.server
import json
import os
import re
import shutil
import socketserver
import ssl
import subprocess
import threading

from common import FAIL, IMAGE_ROOT, SKIP, read_file, read_report
from demo import DEMO_FILES, config

HTTP_PORT, SMTP_PORT, REDIS_PORT, FILEIO_PORT = 18080, 18465, 16379, 443
HOST = "mock.e2e.test"
JIRA_ISSUE = "E2E-1"
# Given to the fake endpoints, and must not be in the logs
FAKE_VALUES = [f"e2e-fake-{service}" for service in ("smtp", "jira", "llm")]
CERTIFICATES = "/etc/ssl/certs/ca-certificates.crt"


class Records:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = []

    def add(self, kind, path, body):
        with self.lock:
            self.items.append({"kind": kind, "path": path, "body": body})

    def find(self, kind, path=""):
        with self.lock:
            return [
                item
                for item in self.items
                if item["kind"] == kind and path in item["path"]
            ]


RECORDS = Records()


class HttpHandler(http.server.BaseHTTPRequestHandler):
    kind = "http"

    def log_message(self, *_args):
        pass

    def answer(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        RECORDS.add(self.kind, f"GET {self.path}", "")
        self.answer(200, {"comments": [], "total": 0})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        text = body.decode("utf-8", "replace")
        RECORDS.add(self.kind, f"POST {self.path}", text)
        if self.path.endswith("/chat/completions"):
            message = {"role": "assistant", "content": "E2E-LLM-SUGGESTION"}
            self.answer(200, {"choices": [{"index": 0, "message": message}]})
        else:
            self.answer(
                200, {"id": "1", "link": "https://file.io/e2e", "success": True}
            )


class FileIoHandler(HttpHandler):
    kind = "fileio"


class SmtpHandler(socketserver.StreamRequestHandler):
    def reply(self, text):
        self.wfile.write(f"{text}\r\n".encode())

    def handle(self):
        self.reply("220 e2e")
        for raw in self.rfile:
            command = raw.decode("utf-8", "replace").strip().upper()
            if command.startswith("EHLO"):
                self.reply("250-e2e\r\n250 AUTH PLAIN LOGIN")
            elif command.startswith("AUTH"):
                self.reply("235 ok")
            elif command == "DATA":
                self.reply("354 go")
                lines = []
                for line in self.rfile:
                    if line == b".\r\n":
                        break
                    lines.append(line.decode("utf-8", "replace"))
                RECORDS.add("smtp", "mail", "".join(lines))
                self.reply("250 ok")
            elif command == "QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("250 ok")


# Enough of the Redis protocol for the INFO, XADD and PUBLISH commands of the reporters
class RedisHandler(socketserver.StreamRequestHandler):
    def handle(self):
        while True:
            header = self.rfile.readline()
            if not header.startswith(b"*"):
                return
            command = []
            for _index in range(int(header[1:])):
                size = int(self.rfile.readline()[1:])
                command.append(
                    self.rfile.read(size + 2)[:-2].decode("utf-8", "replace")
                )
            name = command[0].upper()
            RECORDS.add("redis", name, " ".join(command[1:]))
            if name == "HELLO":
                self.wfile.write(f"%1\r\n$5\r\nproto\r\n:{command[1]}\r\n".encode())
            elif name == "INFO":
                info = "redis_version:7.0.0\r\n"
                self.wfile.write(f"${len(info)}\r\n{info}\r\n".encode())
            elif name == "XADD":
                self.wfile.write(b"$3\r\n1-1\r\n")
            elif name == "PUBLISH":
                self.wfile.write(b":1\r\n")
            else:
                self.wfile.write(b"+OK\r\n")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


# Address of the runner for the containers
def docker_gateway(context):
    template = "{{(index .IPAM.Config 0).Gateway}}"
    command = ["docker", "network", "inspect", "bridge", "--format", template]
    return context.run("docker-gateway", command).log.strip()


# A process of the runners of GitHub can already listen on port 443 of 127.0.0.2: this port
# needs an exact address
def start(handler, port, tls=None, address="0.0.0.0"):
    try:
        server = Server((address, port), handler)
    except OSError as error:
        owner = subprocess.run(
            ["sudo", "ss", "-Hltnp", f"sport = :{port}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        raise RuntimeError(f"port {port}: {error}, used by {owner.strip()}") from error
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()


# Certificate of the fake servers, and the usual ones: GitHub is called too
def create_certificate(context, names):
    certificate = os.path.join(context.work_dir, "mock.pem")
    key = os.path.join(context.work_dir, "mock.key")
    context.run(
        "certificate",
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
        + ["-keyout", key, "-out", certificate, "-subj", f"/CN={HOST}"]
        + ["-addext", "subjectAltName=" + ",".join(f"DNS:{name}" for name in names)],
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    subprocess.run(
        ["sudo", "sysctl", "-q", "net.ipv4.ip_unprivileged_port_start=443"], check=True
    )
    bundle = os.path.join(context.work_dir, "certificates.pem")
    with open(bundle, "wb") as output:
        for path in (CERTIFICATES, certificate):
            with open(path, "rb") as file:
                shutil.copyfileobj(file, output)
    return tls, bundle


def start_endpoints(context):
    tls, bundle = create_certificate(context, (HOST, "file.io"))
    start(HttpHandler, HTTP_PORT)
    start(FileIoHandler, FILEIO_PORT, tls, docker_gateway(context))
    start(SmtpHandler, SMTP_PORT, tls)
    start(RedisHandler, REDIS_PORT)
    return bundle


def docker_lint(
    context,
    name,
    variables,
    bundle=None,
    hosts=("file.io",),
    linters=None,
    files=DEMO_FILES,
):
    folder = context.workspace(name, files, config(linters=linters))
    command = ["docker", "run", "--rm", "-v", f"{folder}:/tmp/lint"]
    if bundle:
        for host in (HOST, *hosts):
            command += ["--add-host", f"{host}:host-gateway"]
        command += ["-v", f"{bundle}:/tmp/certificates.pem:ro"]
        command += ["-e", "REQUESTS_CA_BUNDLE=/tmp/certificates.pem"]
    # Names only: Docker reads the values in its environment, they are not in the logs
    for variable in variables:
        command += ["-e", variable]
    command.append(f"{IMAGE_ROOT}-python:{context.megalinter}")
    result = context.run(name, command, env=variables)
    context.own(folder)
    return folder, result


# The reporters read the labels of the pull request opened by the pull-request scenario
def github_context(context):
    token = os.environ.get("E2E_GITHUB_TOKEN", "")
    context.secrets.append(token) if token else None
    return {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_TOKEN": token,
        "GITHUB_REPOSITORY": os.environ["GITHUB_REPOSITORY"],
        "GITHUB_REF": f"refs/pull/{context.args['pull_request']}/merge",
        "GITHUB_SHA": os.environ["GITHUB_SHA"],
        "GITHUB_COMMENT_REPORTER": "false",
    }


def run(context):
    if context.pull("pull-candidate", context.megalinter).code != 0:
        return
    bundle = start_endpoints(context)
    base = f"http://{HOST}:{HTTP_PORT}"
    variables = {
        **github_context(context),
        "API_REPORTER": "true",
        "API_REPORTER_PROVIDER": "grafana",
        "API_REPORTER_URL": f"{base}/loki/api/v1/push",
        "API_REPORTER_METRICS_URL": f"{base}/metrics",
        "WEBHOOK_REPORTER": "true",
        "WEBHOOK_REPORTER_URL": f"{base}/webhook",
        "REDIS_REPORTER": "true",
        "REDIS_LINTER_REPORTER": "true",
        "REDIS_REPORTER_HOST": HOST,
        "REDIS_REPORTER_PORT": str(REDIS_PORT),
        "REDIS_REPORTER_METHOD": "STREAM",
        "EMAIL_REPORTER_EMAIL": "e2e@example.com",
        "EMAIL_REPORTER_SMTP_HOST": HOST,
        "EMAIL_REPORTER_SMTP_PORT": str(SMTP_PORT),
        "EMAIL_REPORTER_SMTP_PASSWORD": FAKE_VALUES[0],
        "FILEIO_REPORTER": "true",
        "JIRA_URL": base,
        "JIRA_USERNAME": "e2e@example.com",
        "JIRA_API_TOKEN": FAKE_VALUES[1],
        "LLM_ADVISOR_ENABLED": "true",
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": FAKE_VALUES[2],
        "OPENAI_BASE_URL": f"{base}/v1",
    }
    folder, result = docker_lint(context, "mocks", variables, bundle)
    _report, linters = read_report(folder)
    context.check(
        "RUN", len(linters) > 0, f"exit code {result.code}, {len(linters)} linters"
    )
    check_received(context, folder, result)
    real_services(context)


def check_received(context, folder, result):
    def bodies(kind, path=""):
        return [item["body"] for item in RECORDS.find(kind, path)]

    def contains(check_id, received, text, log_pattern):
        context.check(
            check_id,
            any(text in body for body in received),
            f"{len(received)} received, {result.excerpt(log_pattern, 2)}",
        )

    contains("API-LOGS", bodies("http", "/loki/"), "PYTHON_RUFF", "(?i)api ?reporter")
    contains(
        "API-METRICS", bodies("http", "/metrics"), "linter_run", "(?i)api ?reporter"
    )
    webhook = bodies("http", "/webhook")
    contains("WEBHOOK", webhook, "megalinterComplete", "(?i)web ?hook")
    contains("WEBHOOK-LINTER", webhook, "linterComplete", "(?i)web ?hook")
    contains("REDIS", bodies("redis", "XADD"), "linterComplete", "(?i)redis")
    contains("EMAIL", bodies("smtp"), "MegaLinter report", "(?i)email")
    contains("FILEIO", bodies("fileio"), "mega-linter-report.zip", "(?i)file.io")
    contains("JIRA", bodies("http", f"/{JIRA_ISSUE}/comment"), "PYTHON", "(?i)jira")
    contains(
        "LLM-REQUEST", bodies("http", "/chat/completions"), "missing_name", "(?i)llm"
    )
    reports = os.path.join(folder, "megalinter-reports", "linters_logs")
    logs = os.listdir(reports) if os.path.isdir(reports) else []
    context.check(
        "LLM-SUGGESTION",
        "E2E-LLM-SUGGESTION" in result.log
        or any("E2E-LLM-SUGGESTION" in read_file(reports, name) for name in logs),
        "the answer of the model is in the console or in the linter logs",
    )
    leaked = [secret for secret in FAKE_VALUES if secret in result.log]
    context.check("NO-CREDENTIALS-IN-LOG", not leaked, f"in the console: {leaked}")


def real_services(context):
    services = json.loads(os.environ.get("E2E_SERVICES") or "{}")
    if not services:
        context.record("REAL-SERVICES", SKIP, "no E2E_SERVICE_ variable in .env")
        return
    for value in services.values():
        print(f"::add-mask::{value}", flush=True)
        context.secrets.append(value)
    _folder, result = docker_lint(
        context, "real-services", {**github_context(context), **services}
    )
    problems = [
        line
        for line in result.log.splitlines()
        if re.search(r"(?i)reporter|llm", line)
        and re.search(r"(?i)error (posting|while)|unable to|failed|fatal", line)
    ]
    context.check(
        "REAL-SERVICES",
        result.code in (0, 1) and not problems,
        problems or f"variables: {sorted(services)}",
        otherwise=FAIL,
    )
