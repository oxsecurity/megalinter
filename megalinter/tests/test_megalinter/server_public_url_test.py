import socket
import unittest
from unittest import mock

from pydantic import ValidationError
from server.types import AnalysisRequestInput

PUBLIC_ADDRESS = "93.184.216.34"


def resolve_to(*addresses):
    return mock.patch(
        "socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
            for address in addresses
        ],
    )


class ServerRequestUrlTest(unittest.TestCase):
    def test_public_urls_are_accepted(self):
        with resolve_to(PUBLIC_ADDRESS):
            item = AnalysisRequestInput(
                repositoryUrl="https://github.com/example/repo",
                webHookUrl="https://hooks.example.test/result",
            )
        self.assertEqual(item.repositoryUrl, "https://github.com/example/repo")
        self.assertEqual(item.webHookUrl, "https://hooks.example.test/result")

    def test_private_or_non_http_urls_are_rejected(self):
        for field in ("repositoryUrl", "webHookUrl"):
            for url in [
                "http://127.0.0.1/admin",
                "http://169.254.169.254/latest/meta-data/",
                "http://[::1]/",
                "http://2852039166/",
                "file:///etc/passwd",
            ]:
                with (
                    self.subTest(field=field, url=url),
                    self.assertRaises(ValidationError),
                ):
                    AnalysisRequestInput(**{field: url})

    def test_host_resolving_to_private_address_is_rejected(self):
        with (
            resolve_to(PUBLIC_ADDRESS, "10.0.0.5"),
            self.assertRaises(ValidationError),
        ):
            AnalysisRequestInput(repositoryUrl="https://internal.example.test/repo")
