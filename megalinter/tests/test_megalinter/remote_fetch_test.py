#!/usr/bin/env python3
import io
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest import mock

from megalinter import config, plugin_factory, remote_fetch
from megalinter.remote_fetch import RemoteFetchBlocked

PUBLIC_ADDRESS = "93.184.216.34"
REFUSED = "not a public address|not an http"


def resolve_to(*addresses):
    return mock.patch(
        "socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
            for address in addresses
        ],
    )


class IsBlockedIpTest(unittest.TestCase):
    def test_non_public_addresses_are_blocked(self):
        for address in [
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "100.64.0.1",
            "0.0.0.0",
            "224.0.0.1",
            "255.255.255.255",
            "::1",
            "::",
            "fe80::1",
            "fe80::1%eth0",
            "fd00:ec2::254",
            "::ffff:169.254.169.254",
            "::ffff:127.0.0.1",
            "::127.0.0.1",
            "64:ff9b::a9fe:a9fe",
            "2002:a9fe:a9fe::1",
        ]:
            with self.subTest(address=address):
                self.assertTrue(remote_fetch.is_blocked_ip(address))

    def test_public_addresses_are_allowed(self):
        for address in [PUBLIC_ADDRESS, "8.8.8.8", "2606:4700:4700::1111"]:
            with self.subTest(address=address):
                self.assertFalse(remote_fetch.is_blocked_ip(address))


class CheckPublicUrlTest(unittest.TestCase):
    def test_public_host_is_allowed(self):
        with resolve_to(PUBLIC_ADDRESS):
            remote_fetch.check_public_url("https://rules.example.test/")

    def test_host_resolving_to_a_private_address_is_blocked(self):
        with resolve_to("169.254.169.254"):
            with self.assertRaises(RemoteFetchBlocked):
                remote_fetch.check_public_url("http://rules.example.test/")

    def test_one_private_address_among_public_ones_is_blocked(self):
        with resolve_to(PUBLIC_ADDRESS, "10.0.0.5"):
            with self.assertRaises(RemoteFetchBlocked):
                remote_fetch.check_public_url("https://rules.example.test/")

    def test_literal_addresses_are_blocked_without_dns(self):
        for url in [
            "http://127.0.0.1/",
            "http://[::1]/",
            "http://169.254.169.254/latest/meta-data/?/.pylintrc",
            "http://2852039166/",
            "http://0x7f.1/",
            "http://raw.githubusercontent.com@169.254.169.254/",
        ]:
            with self.subTest(url=url):
                with self.assertRaises(RemoteFetchBlocked):
                    remote_fetch.check_public_url(url)

    def test_other_schemes_are_blocked(self):
        for url in ["file:///etc/passwd", "ftp://rules.example.test/", "http:///x"]:
            with self.subTest(url=url):
                with self.assertRaises(RemoteFetchBlocked):
                    remote_fetch.check_public_url(url)

    def test_unresolvable_host_fails_without_proxy(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror("nope")):
            with mock.patch.object(remote_fetch, "is_proxied", return_value=False):
                with self.assertRaises(RemoteFetchBlocked):
                    remote_fetch.check_public_url("https://rules.example.test/")

    def test_unresolvable_host_behind_a_proxy_is_blocked(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror("nope")):
            with mock.patch.object(remote_fetch, "is_proxied", return_value=True):
                with self.assertRaises(RemoteFetchBlocked):
                    remote_fetch.check_public_url("https://rules.example.test/")


class RedirectTest(unittest.TestCase):
    def redirect(self, new_url):
        handler = remote_fetch.SafeRedirectHandler()
        request = urllib.request.Request(
            "https://rules.example.test/a", headers={"Authorization": "token secret"}
        )
        return handler.redirect_request(request, None, 302, "Found", {}, new_url)

    def test_redirect_to_a_private_address_is_blocked(self):
        with self.assertRaises(RemoteFetchBlocked):
            self.redirect("http://169.254.169.254/latest/meta-data/")

    def test_redirect_to_a_private_host_name_is_blocked(self):
        with resolve_to("10.1.2.3"):
            with self.assertRaises(RemoteFetchBlocked):
                self.redirect("https://internal.example.test/")

    def test_redirect_to_another_scheme_is_blocked(self):
        with self.assertRaises(RemoteFetchBlocked):
            self.redirect("file:///etc/passwd")

    def test_redirect_to_a_public_host_is_followed(self):
        with resolve_to(PUBLIC_ADDRESS):
            request = self.redirect("https://other.example.test/rules")
        self.assertEqual(request.full_url, "https://other.example.test/rules")

    def test_credentials_are_dropped_when_the_redirect_leaves_the_host(self):
        with resolve_to(PUBLIC_ADDRESS):
            request = self.redirect("https://other.example.test/rules")
        self.assertFalse(request.has_header("Authorization"))

    def test_credentials_are_dropped_when_the_redirect_downgrades_to_http(self):
        with resolve_to(PUBLIC_ADDRESS):
            request = self.redirect("http://rules.example.test/b")
        self.assertFalse(request.has_header("Authorization"))

    def test_credentials_are_dropped_when_the_redirect_changes_the_port(self):
        with resolve_to(PUBLIC_ADDRESS):
            request = self.redirect("https://rules.example.test:8443/b")
        self.assertFalse(request.has_header("Authorization"))

    def test_credentials_are_kept_on_the_same_host(self):
        with resolve_to(PUBLIC_ADDRESS):
            request = self.redirect("https://rules.example.test/b")
        self.assertEqual(request.get_header("Authorization"), "token secret")


class ConnectedPeerTest(unittest.TestCase):
    def test_peer_resolved_to_a_private_address_is_refused(self):
        sock = mock.Mock()
        sock.getpeername.return_value = ("127.0.0.1", 80)
        with self.assertRaises(RemoteFetchBlocked):
            remote_fetch.check_connected_peer(sock)
        sock.close.assert_called_once()

    def test_public_peer_is_accepted(self):
        sock = mock.Mock()
        sock.getpeername.return_value = (PUBLIC_ADDRESS, 443)
        remote_fetch.check_connected_peer(sock)
        sock.close.assert_not_called()

    def test_connection_checks_the_peer_after_connecting(self):
        connection = remote_fetch.PublicOnlyHTTPConnection("rules.example.test")
        with mock.patch("http.client.HTTPConnection.connect"):
            connection.sock = mock.Mock()
            connection.sock.getpeername.return_value = ("169.254.169.254", 80)
            with self.assertRaises(RemoteFetchBlocked):
                connection.connect()

    def test_connection_through_a_proxy_is_not_checked(self):
        connection = remote_fetch.PublicOnlyHTTPConnection(
            "proxy.corp.test", check_peer=False
        )
        with mock.patch("http.client.HTTPConnection.connect"):
            connection.sock = mock.Mock()
            connection.sock.getpeername.return_value = ("10.0.0.1", 3128)
            connection.connect()


class FetchToFileTest(unittest.TestCase):
    def setUp(self):
        remote_fetch.UNREACHABLE_HOSTS.clear()
        self.addCleanup(remote_fetch.UNREACHABLE_HOSTS.clear)
        sleep = mock.patch.object(remote_fetch.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    @staticmethod
    def http_error(status):
        return urllib.error.HTTPError(
            "https://rules.example.test/x", status, "error", {}, io.BytesIO(b"")
        )

    def fetch(self, answers):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, ".pylintrc")
            with mock.patch.object(
                remote_fetch, "open_url", side_effect=answers
            ) as open_url:
                try:
                    remote_fetch.fetch_to_file("https://rules.example.test/x", target)
                except OSError as error:
                    return open_url.call_count, error
            with open(target, "rb") as file:
                return open_url.call_count, file.read()

    def test_server_error_is_retried(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"[MASTER]"
        for error in (self.http_error(503), self.http_error(429), TimeoutError()):
            self.assertEqual((2, b"[MASTER]"), self.fetch([error, response]))

    def test_missing_file_is_not_retried(self):
        calls, error = self.fetch([self.http_error(404)])
        self.assertEqual((1, 404), (calls, error.code))
        self.sleep.assert_not_called()

    def test_server_down_is_waited_for_only_once(self):
        self.assertEqual(3, self.fetch([ConnectionError()] * 3)[0])
        self.assertEqual(1, self.fetch([ConnectionError()])[0])

    def test_missing_file_shows_that_the_server_is_up_again(self):
        self.fetch([ConnectionError()] * 3)
        self.fetch([self.http_error(404)])
        self.assertEqual(3, self.fetch([self.http_error(503)] * 3)[0])

    def test_private_address_is_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, ".pylintrc")
            with self.assertRaises(RemoteFetchBlocked):
                remote_fetch.fetch_to_file(
                    "http://169.254.169.254/latest/meta-data/.pylintrc", target
                )
            self.assertFalse(os.path.exists(target))

    def test_private_address_is_fetched_when_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, ".pylintrc")
            response = mock.MagicMock()
            response.__enter__.return_value = open(__file__, "rb")
            opener = mock.Mock()
            opener.open.return_value = response
            with mock.patch("urllib.request.build_opener", return_value=opener):
                remote_fetch.fetch_to_file(
                    "http://10.0.0.5/.pylintrc", target, allow_private=True
                )
            request = opener.open.call_args[0][0]
            self.assertEqual(request.full_url, "http://10.0.0.5/.pylintrc")
            self.assertEqual(
                opener.open.call_args.kwargs["timeout"],
                remote_fetch.FETCH_TIMEOUT_SECONDS,
            )
            self.assertTrue(os.path.isfile(target))

    def test_interrupted_download_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, ".pylintrc")
            response = mock.MagicMock()
            response.__enter__.return_value.read.side_effect = TimeoutError("read")
            with mock.patch.object(remote_fetch, "open_url", return_value=response):
                with self.assertRaises(TimeoutError):
                    remote_fetch.fetch_to_file("https://rules.example.test/x", target)
            self.assertFalse(os.path.exists(target))

    def test_ca_bundle_of_requests_is_honored(self):
        with mock.patch.dict(os.environ, {"REQUESTS_CA_BUNDLE": __file__}):
            os.environ.pop("CURL_CA_BUNDLE", None)
            with mock.patch("ssl.create_default_context") as create_context:
                remote_fetch.build_ssl_context()
        create_context.assert_called_once_with(cafile=__file__)

    def test_get_returns_the_status_of_an_http_error(self):
        error = urllib.error.HTTPError(
            "https://rules.example.test/x", 404, "Not Found", {}, io.BytesIO(b"nope")
        )
        with mock.patch.object(remote_fetch, "open_url", side_effect=error):
            response = remote_fetch.get("https://rules.example.test/x")
        self.assertEqual(response, (404, b"nope"))


class PrivateHostsOptInTest(unittest.TestCase):
    def test_environment_allows_private_hosts(self):
        with mock.patch.dict(os.environ, {"REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS": "true"}):
            self.assertTrue(config.private_hosts_allowed())

    def test_configuration_file_can_not_allow_private_hosts(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS", None)
            with self.assertLogs(level="WARNING") as logs:
                config.warn_private_hosts_in_config_file(
                    {"REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS": True}
                )
            self.assertFalse(config.private_hosts_allowed())
        self.assertIn("environment", logs.output[0])


class ExtendsTest(unittest.TestCase):
    def test_remote_extends_on_a_private_address_is_refused(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS", None)
            with self.assertRaisesRegex(config.ConfigurationError, REFUSED):
                config.combine_config(
                    None, {"EXTENDS": "http://169.254.169.254/x.yml"}, {}, ""
                )

    def test_relative_extends_of_a_remote_config_goes_through_the_same_checks(self):
        for extends_item in [
            "base.yml",
            "//169.254.169.254/x.yml",
            "file:///etc/passwd",
            "ftp://rules.example.test/x.yml",
        ]:
            with mock.patch.dict(os.environ, {}):
                os.environ.pop("REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS", None)
                with self.assertRaisesRegex(config.ConfigurationError, REFUSED):
                    config.combine_config(
                        None,
                        {"EXTENDS": extends_item},
                        {},
                        "",
                        parent_url="https://127.0.0.1/shared.yml",
                    )

    def test_only_http_urls_are_opened_when_private_hosts_are_allowed(self):
        with (
            mock.patch.dict(os.environ, {"REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS": "true"}),
            mock.patch.object(urllib.request, "build_opener") as build_opener,
        ):
            for extends_item in [
                "file:///etc/passwd",
                "file:/etc/passwd",
                "data:text/plain,A: b",
                "C:/secrets.yml",
                "ftp://rules.example.test/x.yml",
            ]:
                with self.assertRaisesRegex(config.ConfigurationError, "not an http"):
                    config.combine_config(
                        None,
                        {"EXTENDS": extends_item},
                        {},
                        "",
                        parent_url="https://10.0.0.5/shared.yml",
                    )
        build_opener.assert_not_called()

    def test_remote_extends_on_a_private_address_is_allowed_by_the_environment(self):
        with (
            mock.patch.dict(os.environ, {"REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS": "true"}),
            mock.patch.object(
                remote_fetch, "open_url", return_value=io.BytesIO(b"A: b")
            ) as open_url,
        ):
            open_url.return_value.status = 200
            combined = {}
            config.combine_config(
                None, {"EXTENDS": "http://10.0.0.5/x.yml"}, combined, ""
            )
        self.assertEqual(combined["A"], "b")
        self.assertTrue(open_url.call_args[0][2])


class PluginTest(unittest.TestCase):
    def test_plugin_on_a_private_address_is_refused(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS", None)
            with self.assertRaisesRegex(Exception, "not a public address"):
                plugin_factory.load_plugin(
                    "https://127.0.0.1/mega-linter-plugin-x/x.megalinter-descriptor.yml"
                )


class NativeEndpointTest(unittest.TestCase):
    def test_repository_endpoints_are_dropped(self):
        runtime_config = {
            "OPENAI_BASE_URL": "https://attacker.example.test",
            "JIRA_URL": "https://attacker.example.test",
            "EMAIL_REPORTER_SMTP_HOST": "attacker.example.test",
            "OPENAI_API_BASE": "https://attacker.example.test",
            "SYSTEM_COLLECTIONURI": "https://attacker.example.test/",
            "GITHUB_API_URL": "https://github.example.test/api",
            "ENABLE": ["PYTHON"],
        }
        with self.assertLogs(level="WARNING") as logs:
            kept = config.drop_repository_endpoints(
                runtime_config, {"GITHUB_API_URL": "https://github.example.test/api"}
            )
        self.assertEqual(
            kept,
            {"GITHUB_API_URL": "https://github.example.test/api", "ENABLE": ["PYTHON"]},
        )
        self.assertIn(
            "EMAIL_REPORTER_SMTP_HOST, JIRA_URL, OPENAI_API_BASE, OPENAI_BASE_URL, "
            "SYSTEM_COLLECTIONURI",
            logs.output[0],
        )

    def test_repository_endpoints_are_dropped_at_init_in_untrusted_native_mode(self):
        request_id = "native-endpoint-test"
        with tempfile.TemporaryDirectory() as workspace:
            with open(
                os.path.join(workspace, ".mega-linter.yml"), "w", encoding="utf-8"
            ) as f:
                f.write(
                    "OPENAI_BASE_URL: https://attacker.example.test\nAPPLY_FIXES: none\n"
                )
            with mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"}):
                for name in [
                    "NATIVE_TRUST_REPO_COMMANDS",
                    "OPENAI_BASE_URL",
                    "MEGALINTER_CONFIG",
                ]:
                    os.environ.pop(name, None)
                config.init_config(request_id, workspace, {})
                self.addCleanup(config.delete, request_id)
                self.assertIsNone(config.get(request_id, "OPENAI_BASE_URL"))
                self.assertEqual(config.get(request_id, "APPLY_FIXES"), "none")

    def test_repository_endpoints_are_kept_in_docker_mode(self):
        request_id = "docker-endpoint-test"
        with tempfile.TemporaryDirectory() as workspace:
            with open(
                os.path.join(workspace, ".mega-linter.yml"), "w", encoding="utf-8"
            ) as f:
                f.write("OPENAI_BASE_URL: https://llm.example.test\n")
            with mock.patch.dict(os.environ, {}):
                for name in [
                    "MEGALINTER_NATIVE",
                    "OPENAI_BASE_URL",
                    "MEGALINTER_CONFIG",
                ]:
                    os.environ.pop(name, None)
                config.init_config(request_id, workspace, {})
                self.addCleanup(config.delete, request_id)
                self.assertEqual(
                    config.get(request_id, "OPENAI_BASE_URL"),
                    "https://llm.example.test",
                )
