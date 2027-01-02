#!/usr/bin/env python3
"""
Unit tests: the URLs received by MegaLinter Server must not reach the internal network
"""

import asyncio
import base64
import contextlib
import importlib
import logging.config
import os
import socket
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest import mock

import git
from megalinter import config, remote_fetch, request_url, utils_reporter
from megalinter.remote_fetch import RemoteFetchBlocked

PUBLIC_IP = "93.184.216.34"
PUBLIC_IPV6 = "2606:2800:220:1:248:1893:25c8:1946"
PRIVATE_URLS = [
    "http://127.0.0.1/",
    "http://127.1/",
    "http://2130706433/",
    "http://0x7f000001/",
    "http://10.0.0.5:8080/repo",
    "http://169.254.169.254/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://user@127.0.0.1/",
]
INVALID_URLS = [
    "file:///srv/repo",
    "/srv/repo",
    "git@example.test:repo.git",
    "ssh://git@example.test/repo",
    "ext::sh -c true",
    "ftp://example.test/",
    "http://",
    "http:///repo",
    "http://example.test\\@127.0.0.1/",
    "http://a@b@127.0.0.1/",
    "http://example.test /",
    "http://example.test/a\nb",
    "http://\u00e9.test/",
    "http://%3127.0.0.1/",
    "http://example.test./",
    "http://example.test:99999/",
    "http://[::zz]/",
    "--upload-pack=x",
]


def resolve_to(*addresses):
    results = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
        for address in addresses
    ]
    return mock.patch.object(socket, "getaddrinfo", return_value=results)


def environment(**variables):
    names = ("http_proxy", "https_proxy", "all_proxy")
    env = {k: v for k, v in os.environ.items() if k.lower() not in names}
    return mock.patch.dict(os.environ, {**env, **variables}, clear=True)


class LoopbackHandler(BaseHTTPRequestHandler):
    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.received.append((self.path, dict(self.headers), body))
        self.send_response(self.server.status)
        if self.server.status == 302:
            self.send_header("Location", "/redirected")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = answer

    def log_message(self, format, *args):
        pass


class ServerUrlTestCase(unittest.TestCase):
    def setUp(self):
        env = environment(NO_PROXY="", no_proxy="")
        env.start()
        self.addCleanup(config.refresh_env_snapshot)
        self.addCleanup(env.stop)
        config.refresh_env_snapshot()

    def allow_hosts(self, hosts):
        os.environ[request_url.ALLOWED_PRIVATE_HOSTS_VARIABLE] = hosts
        config.refresh_env_snapshot()

    def start_server(self, status=200):
        server = HTTPServer(("127.0.0.1", 0), LoopbackHandler)
        server.status = status
        server.received = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server


class CheckRequestUrlTest(ServerUrlTestCase):
    def test_public_url_returns_the_checked_addresses(self):
        credentials = "user:pw"
        with resolve_to(PUBLIC_IP, PUBLIC_IP, PUBLIC_IPV6):
            self.assertEqual(
                request_url.check_request_url(
                    f"https://{credentials}@example.test/repo.git"
                ),
                [PUBLIC_IP, PUBLIC_IPV6],
            )

    def test_private_addresses_are_refused(self):
        for url in PRIVATE_URLS:
            with self.subTest(url=url), self.assertRaises(RemoteFetchBlocked):
                request_url.check_request_url(url)

    def test_other_and_ambiguous_urls_are_refused(self):
        with resolve_to(PUBLIC_IP):
            for url in INVALID_URLS:
                with self.subTest(url=url), self.assertRaises(RemoteFetchBlocked):
                    request_url.check_request_url(url)

    def test_one_private_address_is_enough_to_refuse(self):
        with resolve_to(PUBLIC_IP, "10.0.0.5"), self.assertRaises(RemoteFetchBlocked):
            request_url.check_request_url("https://example.test/")

    def test_unresolvable_host_is_refused(self):
        for error in (socket.gaierror("nope"), UnicodeError("label too long")):
            with (
                self.subTest(error=error),
                mock.patch.object(socket, "getaddrinfo", side_effect=error),
                self.assertRaises(RemoteFetchBlocked),
            ):
                request_url.check_request_url("https://example.test/")

    def test_allowed_host_is_not_resolved(self):
        self.allow_hosts("Git.example.internal, 10.0.0.5")
        with mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError):
            for url in ("http://GIT.example.internal:3000/a", "http://10.0.0.5/a"):
                self.assertEqual(request_url.check_request_url(url), [])

    def test_allowed_hosts_formats(self):
        for hosts in ("::1", "[::1]", "[::1],git.internal", '["git.internal", "::1"]'):
            with self.subTest(hosts=hosts):
                self.allow_hosts(hosts)
                addresses = request_url.check_request_url("http://[::1]:3000/")
                self.assertEqual(addresses, [])
                with self.assertRaises(RemoteFetchBlocked):
                    request_url.check_request_url("http://127.0.0.1/")

    def test_allowed_host_does_not_allow_others(self):
        self.allow_hosts("git.example.internal")
        with resolve_to("10.0.0.5"):
            for url in (
                "http://other.example.internal/",
                "http://git.example.internal.example.test/",
                "http://git.example.internal@10.0.0.5/",
                "file://git.example.internal/repo",
            ):
                with self.subTest(url=url), self.assertRaises(RemoteFetchBlocked):
                    request_url.check_request_url(url)

    def test_find_refused_field(self):
        request = SimpleNamespace(repositoryUrl=None, webHookUrl="")
        self.assertIsNone(request_url.find_refused_field(request))
        request.webHookUrl = "http://127.0.0.1/"
        self.assertEqual(request_url.find_refused_field(request), "webHookUrl")
        request.repositoryUrl = "file:///srv/repo"
        self.assertEqual(request_url.find_refused_field(request), "repositoryUrl")


class CloneOptionsTest(ServerUrlTestCase):
    def clone(self, url, addresses):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(git.GitCommandError):
                git.Repo.clone_from(
                    url,
                    os.path.join(folder, "clone"),
                    multi_options=request_url.build_clone_options(url, addresses),
                    allow_unsafe_options=True,
                )

    def test_addresses_are_pinned(self):
        self.assertEqual(
            request_url.build_clone_options(
                "https://example.test/repo", [PUBLIC_IP, PUBLIC_IPV6]
            ),
            [
                *request_url.CLONE_OPTIONS,
                "-c http.curloptResolve="
                f"example.test:443:{PUBLIC_IP},[{PUBLIC_IPV6}]",
            ],
        )

    def test_ip_address_and_allowed_host_are_not_pinned(self):
        for url, addresses in (
            (f"http://{PUBLIC_IP}/repo", [PUBLIC_IP]),
            (f"http://[{PUBLIC_IPV6}]/repo", [PUBLIC_IPV6]),
            ("http://git.example.internal/repo", []),
        ):
            self.assertEqual(
                request_url.build_clone_options(url, addresses),
                request_url.CLONE_OPTIONS,
            )

    # The name does not exist: git reaches the server only if it uses the pinned address
    def test_git_connects_to_the_pinned_address_without_redirect(self):
        server = self.start_server(status=302)
        self.clone(
            f"http://git.example.invalid:{server.server_port}/repo", ["127.0.0.1"]
        )
        paths = [path for path, _headers, _body in server.received]
        self.assertEqual(paths, ["/repo/info/refs?service=git-upload-pack"])

    # .lfsconfig belongs to the cloned repository: Git LFS must not call its server
    def test_git_lfs_server_of_the_repository_is_not_called(self):
        server = self.start_server()
        pointer = (
            "version https://git-lfs.github.com/spec/v1\n"
            f"oid sha256:{'a' * 64}\nsize 12\n"
        )
        files = {
            ".gitattributes": "*.bin filter=lfs -text\n",
            ".lfsconfig": f"[lfs]\n\turl = http://127.0.0.1:{server.server_port}/\n",
            "file.bin": pointer,
        }
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            source = os.path.join(folder, "source")
            clone = os.path.join(folder, "clone")
            with git.Repo.init(source) as repo:
                with repo.config_writer() as writer:
                    writer.set_value("user", "name", "test")
                    writer.set_value("user", "email", "test@example.test")
                for name, content in files.items():
                    with open(
                        os.path.join(source, name), "w", encoding="utf-8", newline="\n"
                    ) as file:
                        file.write(content)
                repo.git.add("--all")
                repo.git.commit("-m", "test", "--no-gpg-sign")
            git.Repo.clone_from(
                source,
                clone,
                multi_options=request_url.build_clone_options(
                    "https://example.test/repo", []
                ),
                allow_unsafe_options=True,
            ).close()
            with open(os.path.join(clone, "file.bin"), encoding="utf-8") as file:
                self.assertEqual(file.read(), pointer)
        self.assertEqual(server.received, [])


class RequestWebhookTest(ServerUrlTestCase):
    def post(self, url, from_request=True):
        request_id = "server_request_url_test"
        params = {"WEBHOOK_REPORTER_BEARER_TOKEN": "token-of-the-server"}
        if from_request:
            params["WEBHOOK_REPORTER_URL_FROM_REQUEST"] = "true"
        config.set_config(request_id, params)
        self.addCleanup(config.RUN_CONFIGS.pop, request_id, None)
        reporter = SimpleNamespace(
            scope="mega-linter", master=SimpleNamespace(request_id=request_id)
        )
        utils_reporter.post_webhook_message(url, {"a": "é"}, reporter, "event")

    def test_private_url_is_not_called(self):
        server = self.start_server()
        with self.assertLogs(level="WARNING"):
            self.post(f"http://127.0.0.1:{server.server_port}/hook")
        self.assertEqual(server.received, [])

    # The name is public when it is checked, then private when it is called
    def test_address_changed_after_the_check_is_not_called(self):
        server = self.start_server()
        with (
            mock.patch.object(
                request_url, "check_request_url", return_value=[PUBLIC_IP]
            ),
            self.assertLogs(level="WARNING") as logs,
        ):
            self.post(f"http://127.0.0.1:{server.server_port}/hook")
        self.assertIn("not a public address", logs.output[0])
        self.assertEqual(server.received, [])

    def test_allowed_host_is_called_without_the_token(self):
        server = self.start_server()
        self.allow_hosts("127.0.0.1")
        self.post(f"http://127.0.0.1:{server.server_port}/hook?key=1")
        [(path, headers, body)] = server.received
        self.assertEqual(path, "/hook?key=1")
        self.assertNotIn("authorization", [name.lower() for name in headers])
        self.assertEqual(headers["User-Agent"], "MegaLinter")
        self.assertEqual(body, b'{"a": "\\u00e9"}')

    def test_credentials_of_the_url_are_sent(self):
        server = self.start_server()
        self.allow_hosts("127.0.0.1")
        self.post(f"http://user:p%40ss@127.0.0.1:{server.server_port}/hook")
        [(path, headers, _body)] = server.received
        self.assertEqual(path, "/hook")
        credentials = base64.b64encode(b"user:p@ss").decode()
        self.assertEqual(headers["Authorization"], f"Basic {credentials}")

    def test_redirect_is_not_followed(self):
        server = self.start_server(status=302)
        self.allow_hosts("127.0.0.1")
        with self.assertLogs(level="WARNING"):
            self.post(f"http://127.0.0.1:{server.server_port}/hook")
        self.assertEqual([received[0] for received in server.received], ["/hook"])

    def test_other_runs_still_call_internal_webhooks_with_the_token(self):
        server = self.start_server()
        self.post(f"http://127.0.0.1:{server.server_port}/hook", from_request=False)
        [(_path, headers, _body)] = server.received
        self.assertEqual(headers["authorization"], "Bearer token-of-the-server")


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeFastAPI:
    version = "test"

    def __init__(self, **kwargs):
        self.options = kwargs
        self.middlewares = {}

    def add_middleware(self, middleware, **kwargs):
        self.middlewares[middleware] = kwargs

    def post(self, *_args, **_kwargs):
        return lambda function: function


async def fake_run_in_threadpool(function, *args):
    return function(*args)


def fake_module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


# The libraries of the server are only installed in its own images
@contextlib.contextmanager
def server_modules():
    fakes = [
        fake_module("aiofiles"),
        fake_module(
            "fastapi",
            FastAPI=FakeFastAPI,
            HTTPException=FakeHTTPException,
            UploadFile=object,
            status=SimpleNamespace(
                HTTP_201_CREATED=201, HTTP_400_BAD_REQUEST=400, HTTP_404_NOT_FOUND=404
            ),
        ),
        fake_module("fastapi.concurrency", run_in_threadpool=fake_run_in_threadpool),
        fake_module("fastapi.middleware"),
        fake_module("fastapi.middleware.cors", CORSMiddleware=object),
        fake_module("pygments", lexers=None),
        fake_module("redis", Redis=mock.MagicMock()),
        fake_module("rq", Queue=mock.MagicMock()),
        fake_module(
            "server.types",
            AnalysisRequestInput=SimpleNamespace,
            AnalysisRequestOutput=SimpleNamespace,
            AnalysisStatus=type("AnalysisStatus", (), {"NEW": "new"}),
        ),
    ]
    with (
        mock.patch.dict(sys.modules, {fake.__name__: fake for fake in fakes}),
        mock.patch.object(logging.config, "fileConfig"),
    ):
        for name in ("server.server", "server.server_worker", "server.errors"):
            sys.modules.pop(name, None)
        yield


def build_request(**fields):
    request = SimpleNamespace(
        fileUploadId=None, snippet=None, repositoryUrl=None, webHookUrl=None
    )
    request.__dict__.update(fields)
    request.model_dump = lambda: fields
    return request


class ServerApiTest(ServerUrlTestCase):
    def request_analysis(self, **fields):
        with server_modules():
            server = importlib.import_module("server.server")
            answer = asyncio.run(server.request_analysis(build_request(**fields)))
            return answer, server.q.enqueue

    def test_refused_url_is_a_client_error(self):
        for field in request_url.URL_FIELDS:
            for url in ("file:///srv/repo", "http://10.0.0.5/"):
                with self.subTest(field=field, url=url):
                    with self.assertRaises(FakeHTTPException) as raised:
                        self.request_analysis(**{field: url})
                    self.assertEqual(raised.exception.status_code, 400)
                    self.assertIn(field, raised.exception.detail)
                    # The answer does not describe the internal network
                    self.assertNotIn("10.0.0.5", raised.exception.detail)

    def test_public_urls_are_queued(self):
        with resolve_to(PUBLIC_IP):
            _answer, enqueue = self.request_analysis(
                repositoryUrl="https://example.test/repo",
                webHookUrl="https://example.test/hook",
            )
        enqueue.assert_called_once()


class ServerWorkerTest(ServerUrlTestCase):
    def initialize(self, worker, **fields):
        analysis = worker.MegaLinterAnalysis()
        analysis.initialize(build_request(**fields), "RQ_test", "SRV_test")
        return analysis

    @contextlib.contextmanager
    def worker(self):
        with server_modules():
            worker = importlib.import_module("server.server_worker")
            with (
                mock.patch.object(
                    worker.MegalinterServerException, "send_redis_message"
                ) as send,
                mock.patch.object(worker.git.Repo, "clone_from") as clone,
            ):
                yield worker, send, clone

    def test_refused_urls_are_reported(self):
        for field in request_url.URL_FIELDS:
            with self.subTest(field=field), self.worker() as (worker, send, _clone):
                with self.assertRaises(worker.MegalinterServerException) as raised:
                    self.initialize(worker, **{field: "http://127.0.0.1/"})
                self.assertEqual(raised.exception.error_code, "requestUrlRefused")
                send.assert_called_once()

    def test_repository_is_checked_again_before_the_clone(self):
        with self.worker() as (worker, send, clone):
            with resolve_to(PUBLIC_IP):
                analysis = self.initialize(
                    worker, repositoryUrl="https://example.test/repo"
                )
            with resolve_to("127.0.0.1"):
                with self.assertRaises(worker.MegalinterServerException):
                    analysis.initialize_files()
            send.assert_called_once()
            clone.assert_not_called()

    def test_clone_uses_the_checked_address(self):
        with self.worker() as (worker, _send, clone), resolve_to(PUBLIC_IP):
            analysis = self.initialize(
                worker, repositoryUrl="https://example.test/repo"
            )
            with mock.patch.object(analysis, "create_temp_dir", return_value="temp"):
                analysis.initialize_files()
        self.assertEqual(
            clone.call_args.kwargs["multi_options"],
            [
                *request_url.CLONE_OPTIONS,
                f"-c http.curloptResolve=example.test:443:{PUBLIC_IP}",
            ],
        )

    # Always defined, as the parameters have priority over the configuration of the
    # repository, which could otherwise change how the webhook of the server is called
    def test_origin_of_the_webhook_is_always_given(self):
        for url, expected in (("https://example.test/hook", "true"), (None, "false")):
            with (
                self.subTest(url=url),
                self.worker() as (worker, _send, _clone),
                resolve_to(PUBLIC_IP),
            ):
                analysis = self.initialize(worker, webHookUrl=url)
                with mock.patch.object(
                    worker.MegaLinter, "Megalinter", side_effect=InterruptedError
                ) as megalinter:
                    with self.assertRaises(InterruptedError):
                        analysis.process()
                params = megalinter.call_args.args[0]
                self.assertEqual(params["WEBHOOK_REPORTER_URL_FROM_REQUEST"], expected)


class RemoteFetchUnchangedTest(ServerUrlTestCase):
    def test_server_variable_does_not_change_remote_configuration(self):
        self.allow_hosts("127.0.0.1")
        with self.assertRaises(RemoteFetchBlocked):
            remote_fetch.check_public_url("http://127.0.0.1/")


if __name__ == "__main__":
    unittest.main()
