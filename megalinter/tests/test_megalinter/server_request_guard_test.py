#!/usr/bin/env python3
"""
Unit tests: the web pages opened by a user of MegaLinter Server can not call its API
"""

import asyncio
import importlib
import json
import os
import unittest

from megalinter import config
from megalinter.tests.test_megalinter.server_request_url_test import (
    ServerUrlTestCase,
    server_modules,
)
from server import request_guard

SITE = "https://site.test"


# Status answered to the request, 200 when it reaches the API
def call(method="POST", path="/analysis", **headers):
    sent = []

    async def app(_scope, _receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [
            (name.replace("_", "-").encode(), value.encode())
            for name, value in headers.items()
        ],
    }
    guard = request_guard.RequestGuardMiddleware(app)
    asyncio.run(guard(scope, None, send))
    if sent[0]["status"] != 200:
        # Same format as the other errors of the API
        assert json.loads(sent[1]["body"])["detail"]
    return sent[0]["status"]


class RequestGuardTestCase(ServerUrlTestCase):
    def set_variable(self, name, value):
        os.environ[name] = value
        config.refresh_env_snapshot()


class RequestHostTest(RequestGuardTestCase):
    def test_local_names_and_addresses(self):
        for host in (
            "localhost",
            "localhost:8000",
            "LOCALHOST:8000",
            "127.0.0.1:8000",
            "[::1]",
            "[::1]:8000",
            "192.168.1.20:8000",
        ):
            for method in ("GET", "POST"):
                with self.subTest(host=host, method=method):
                    self.assertEqual(call(method, host=host), 200)

    def test_other_names_are_refused(self):
        for host in (
            "site.test",
            "site.test:8000",
            "localhost.site.test",
            "127.0.0.1.site.test",
            "localhost:8000@site.test",
            "localhost:8000:8000",
            "::1",
            "[site.test]:8000",
            "127.0.0.1\n",
            "",
        ):
            for method in ("GET", "POST", "OPTIONS"):
                with self.subTest(host=host, method=method):
                    self.assertEqual(call(method, host=host), 400)
        self.assertEqual(call("GET"), 400)

    # The page is on the same site for the browser, once its name targets the server
    def test_rebound_name_is_refused(self):
        status = call(
            host="site.test:8000",
            origin="http://site.test:8000",
            sec_fetch_site="same-origin",
        )
        self.assertEqual(status, 400)

    def test_listed_names(self):
        names = "lint.example.com, MegaLinter_Server_API"
        self.set_variable("MEGALINTER_SERVER_ALLOWED_HOSTS", names)
        for host in (
            "lint.example.com",
            "Lint.Example.com:443",
            "megalinter_server_api:8000",
            "localhost:8000",
        ):
            with self.subTest(host=host):
                self.assertEqual(call(host=host), 200)
        for host in ("example.com", "a.lint.example.com", "site.test"):
            with self.subTest(host=host):
                self.assertEqual(call(host=host), 400)

    def test_every_name_allowed(self):
        self.set_variable("MEGALINTER_SERVER_ALLOWED_HOSTS", "*")
        self.assertEqual(call(host="any.test"), 200)
        self.assertEqual(call(host="any.test", origin=SITE), 403)

    def test_refused_request_does_not_reach_the_api(self):
        with self.assertLogs(level="WARNING") as logs:
            call(host="site.test")
        self.assertIn("'site.test'", logs.output[0])


class RequestOriginTest(RequestGuardTestCase):
    host = "localhost:8000"

    def test_other_clients_than_browsers(self):
        self.assertEqual(call(host=self.host), 200)

    def test_page_of_another_site(self):
        for headers in (
            {"origin": SITE, "sec_fetch_site": "cross-site"},
            {"origin": SITE},
            {"sec_fetch_site": "cross-site"},
            # Another port of the machine, sandboxed frame or local file
            {"origin": "http://localhost:3000", "sec_fetch_site": "same-site"},
            {"origin": "http://localhost:3000"},
            {"origin": "null", "sec_fetch_site": "cross-site"},
            {"origin": "null"},
            {"origin": "http://localhost:8000.site.test"},
        ):
            for path in ("/analysis", "/upload-file"):
                with self.subTest(headers=headers, path=path):
                    self.assertEqual(call(path=path, host=self.host, **headers), 403)

    def test_page_of_the_api(self):
        for headers in (
            {"origin": "http://localhost:8000", "sec_fetch_site": "same-origin"},
            {"origin": "http://localhost:8000"},
            # Behind a proxy that receives https, or that changes the host
            {"origin": "https://localhost:8000"},
            {"origin": "https://lint.example.com", "sec_fetch_site": "same-origin"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(call(host=self.host, **headers), 200)

    # Opening the documentation of the API from a link
    def test_reading_from_a_link(self):
        for method in ("GET", "HEAD"):
            status = call(method, "/docs", host=self.host, sec_fetch_site="cross-site")
            self.assertEqual(status, 200)

    def test_listed_origins(self):
        origins = "https://ui.example.com/, http://[::1]:3000"
        self.set_variable("MEGALINTER_SERVER_ALLOWED_ORIGINS", origins)
        for origin in ("https://ui.example.com", "http://[::1]:3000"):
            with self.subTest(origin=origin):
                status = call(
                    host=self.host, origin=origin, sec_fetch_site="cross-site"
                )
                self.assertEqual(status, 200)
        for origin in (SITE, "http://ui.example.com", "https://ui.example.com:444"):
            with self.subTest(origin=origin):
                self.assertEqual(call(host=self.host, origin=origin), 403)


class ServerMiddlewaresTest(RequestGuardTestCase):
    def load_middlewares(self):
        with server_modules():
            return importlib.import_module("server.server").app.middlewares

    # CORSMiddleware is replaced by object
    def test_no_cors_by_default(self):
        self.assertEqual(
            list(self.load_middlewares()), [request_guard.RequestGuardMiddleware]
        )

    def test_cors_of_the_listed_origins(self):
        self.set_variable(
            "MEGALINTER_SERVER_ALLOWED_ORIGINS", "https://ui.example.com/"
        )
        middlewares = self.load_middlewares()
        self.assertIn(request_guard.RequestGuardMiddleware, middlewares)
        self.assertEqual(
            middlewares[object]["allow_origins"], ["https://ui.example.com"]
        )


if __name__ == "__main__":
    unittest.main()
