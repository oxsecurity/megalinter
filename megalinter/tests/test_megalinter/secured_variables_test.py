#!/usr/bin/env python3
"""
Unit tests of the variables hidden from the linters and from the debug logs
"""

import json
import os
import unittest
import uuid
from unittest import mock

from megalinter import config, linter_factory
from megalinter.api_providers.ApiProvider import ApiProvider

SCHEMA_FILE = os.path.join(
    os.path.dirname(linter_factory.__file__),
    "descriptors",
    "schemas",
    "megalinter-configuration.jsonschema.json",
)
# Built by parts: the secret scanners of this repository would report them
KEY_START = "-----BEGIN " + "PRIVATE KEY-----"
PRIVATE_KEY = "\n".join([KEY_START, "line-of-key-1", "-----END"])
USER = "user:" + "s3cr3t@"
HIDDEN_NAMES = [
    "AMQP_URL",
    "APIKEY",
    "AZURE_CREDENTIALS",
    "AZURE_PUBLISH_PROFILE",
    "ConnectionStrings__Default",
    "DEPLOY_KEY",
    "GOOGLE_CREDENTIALS",
    "GPG_PASSPHRASE",
    "KUBE_CONFIG",
    "KUBE_CONFIG_DATA",
    "MONGODB_URI",
    "PGPASSWORD",
    "POSTGRES_URL",
    "REDIS_URL",
    "SONAR_LOGIN",
    "SSHPASS",
    "SSH_PASSPHRASE",
    "STRIPE_KEY",
    "TENABLE_APIKEY",
    "VAULT_ROLE_ID",
    "github_token",
    "npm_config_//registry.npmjs.org/:_authToken",
    "npm_token",
    # Already hidden before
    "AWS_SECRET_ACCESS_KEY",
    "GITHUB_TOKEN",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "SFDX_AUTH_URL",
]
VISIBLE_NAMES = [
    # CI platforms
    "ACTIONS_CACHE_URL",
    "AGENT_NAME",
    "BITBUCKET_REPO_FULL_NAME",
    "BUILD_REPOSITORY_URI",
    "CHANGE_ID",
    "CI_API_V4_URL",
    "CI_COMMIT_REF_NAME",
    "CI_JOB_URL",
    "CI_PROJECT_DIR",
    "CI_PROJECT_PATH",
    "CI_REGISTRY",
    "CI_REGISTRY_IMAGE",
    "GITHUB_ACTOR",
    "GITHUB_EVENT_PATH",
    "GITHUB_REF",
    "GITHUB_REPOSITORY",
    "GITHUB_SHA",
    "GITHUB_WORKSPACE",
    "JENKINS_URL",
    "RUNNER_OS",
    "RUNNER_TEMP",
    "SYSTEM_COLLECTIONURI",
    "bamboo_planKey",
    # System and tools
    "HOME",
    "JAVA_HOME",
    "KEYBOARD_LAYOUT",
    "NODE_PATH",
    "PATH",
    "Path",
    "GRYPE_DB_UPDATE_URL",
    "TRIVY_DB_REPOSITORY",
    "VAULT_NAMESPACE",
    # Path of a file, and not its content
    "AWS_SHARED_CREDENTIALS_FILE",
    # Public keys and identifiers
    "CACHE_KEY",
    "GPG_PUBLIC_KEY",
    "JIRA_PROJECT_KEY",
    "PUBLIC_KEY",
    "SONAR_PROJECT_KEY",
    "STRIPE_PUBLISHABLE_KEY",
]
# Variables of MegaLinter hidden by the default list. Before adding a name, check that no
# linter, nor command run by MegaLinter, needs to receive it
HIDDEN_MEGALINTER_VARIABLES = {
    "API_REPORTER_BASIC_AUTH_PASSWORD",
    "API_REPORTER_BASIC_AUTH_USERNAME",
    "API_REPORTER_BEARER_TOKEN",
    "API_REPORTER_DATADOG_API_KEY",
    "API_REPORTER_DATADOG_BEARER_TOKEN",
    "API_REPORTER_ELASTIC_API_KEY",
    "API_REPORTER_METRICS_BASIC_AUTH_PASSWORD",
    "API_REPORTER_METRICS_BASIC_AUTH_USERNAME",
    "API_REPORTER_METRICS_BEARER_TOKEN",
    "API_REPORTER_NEWRELIC_LICENSE_KEY",
    "EMAIL_REPORTER_SMTP_PASSWORD",
    "EMAIL_REPORTER_SMTP_USERNAME",
    "GITLAB_CERTIFICATE_PATH",
}
# Same thing for the variables declared in the descriptors
HIDDEN_LINTER_VARIABLES = {"PAT_GITHUB_COM", "SFDX_AUTH_URL"}


class SecuredVariablesTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.set_config(self.request_id, {})
        self.addCleanup(config.delete, self.request_id)

    def hidden_from_linters(self, variables, allow_list=None):
        config.set_config(self.request_id, variables)
        env = config.build_env(self.request_id, True, allow_list)
        self.assertEqual(list(variables), list(env))
        for name, value in env.items():
            self.assertIn(value, (str(variables[name]), config.HIDDEN_VALUE))
        return {name for name in variables if env[name] == config.HIDDEN_VALUE}

    def hidden_in_logs(self, variables):
        config.set_config(self.request_id, variables)
        secured_variables = config.get_secured_variables(self.request_id)
        return {
            name
            for name, value in variables.items()
            if secured_variables.is_hidden_in_logs(name, value)
        }

    def test_names(self):
        variables = dict.fromkeys(HIDDEN_NAMES + VISIBLE_NAMES, "value")
        self.assertEqual(set(HIDDEN_NAMES), self.hidden_from_linters(variables))
        self.assertEqual(set(HIDDEN_NAMES), self.hidden_in_logs(variables))

    def test_megalinter_variables(self):
        with open(SCHEMA_FILE, encoding="utf-8") as schema_file:
            names = json.load(schema_file)["properties"]
        # Its value would replace the default list
        names.pop("SECURED_ENV_VARIABLES_DEFAULT")
        self.assertEqual(
            HIDDEN_MEGALINTER_VARIABLES,
            self.hidden_from_linters(dict.fromkeys(names, "value"))
            - HIDDEN_LINTER_VARIABLES,
        )

    def test_linter_variables(self):
        names = set()
        for linter in linter_factory.list_all_linters({"request_id": self.request_id}):
            variables = getattr(linter, "variables", None) or []
            names |= {variable["name"] for variable in variables}
            names |= {rule["variable"] for rule in linter.activation_rules}
        self.assertLessEqual(
            self.hidden_from_linters(dict.fromkeys(names, "value")),
            HIDDEN_LINTER_VARIABLES,
        )

    def test_schema_default(self):
        with open(SCHEMA_FILE, encoding="utf-8") as schema_file:
            properties = json.load(schema_file)["properties"]
        self.assertEqual(
            list(config.DEFAULT_SECURED_ENV_VARIABLES),
            properties["SECURED_ENV_VARIABLES_DEFAULT"]["default"],
        )

    def test_credentials_in_values(self):
        hidden = {
            "MY_BACKEND": f"postgres://{USER}db.test:5432/app",
            "MY_CACHE": "redis://:" + "s3cr3t@cache.test",
            "REPO": "https://" + "x" * 24 + "@github.com/a/b",
            "DEPLOYMENT": PRIVATE_KEY,
            "EXTENDS": [f"https://{USER}config.test/base.yml"],
        }
        visible = {
            "SITE": "https://example.test:8080/a@b",
            "GIT": "ssh://git@github.com/a/b.git",
            "CLONE": "https://john@bitbucket.org/a/b",
            "MAIL": "user:name@example.test",
            "SCOPE": "https://registry.test/@org/package",
            "CERTIFICATES": "-----BEGIN PUBLIC KEY-----",
        }
        config.set_config(self.request_id, hidden)
        self.assertEqual(
            {config.HIDDEN_VALUE}, {*config.build_env(self.request_id).values()}
        )
        self.assertEqual(set(hidden), self.hidden_in_logs(hidden))
        self.assertEqual(set(), self.hidden_from_linters(visible))
        self.assertEqual(set(), self.hidden_in_logs(visible))

    # A linter behind an authenticated proxy, or a command installing packages from a private
    # index, needs these credentials
    def test_network_access_is_kept_for_linters(self):
        url = f"https://{USER}network.test:3128"
        variables = dict.fromkeys(
            [
                "ALL_PROXY",
                "GIT_CONFIG_KEY_0",
                "GOPROXY",
                "HTTPS_PROXY",
                "HTTP_PROXY",
                "NPM_CONFIG_REGISTRY",
                "PIP_EXTRA_INDEX_URL",
                "PIP_INDEX_URL",
                "UV_DEFAULT_INDEX",
                "UV_INDEX_URL",
                "http_proxy",
                "https_proxy",
                "npm_config_@org:registry",
            ],
            url,
        )
        self.assertEqual(set(), self.hidden_from_linters(variables))
        self.assertEqual(set(variables), self.hidden_in_logs(variables))

    def test_user_expressions_without_case(self):
        variables = {
            "SECURED_ENV_VARIABLES": "my_secured,(MY.*VAR),(?-i:exact_.*)",
            "MY_SECURED": "a",
            "my_other_var": "b",
            "exact_name": "c",
            "EXACT_NAME": "d",
        }
        self.assertEqual(
            {"MY_SECURED", "my_other_var", "exact_name"},
            self.hidden_from_linters(variables),
        )

    def test_allowed_variables(self):
        variables = {
            "GITHUB_TOKEN": "a",
            "github_token_x": "b",
            "BACKEND": f"https://{USER}backend.test",
        }
        self.assertEqual(
            {"github_token_x"},
            self.hidden_from_linters(variables, ["github_token", "BACKEND"]),
        )

    def test_default_list_replaced(self):
        variables = {
            "SECURED_ENV_VARIABLES_DEFAULT": ["ONLY_THIS"],
            "ONLY_THIS": "a",
            "STRIPE_KEY": "b",
            "BACKEND": f"https://{USER}backend.test",
        }
        self.assertEqual({"ONLY_THIS"}, self.hidden_from_linters(variables))
        self.assertEqual({"ONLY_THIS", "BACKEND"}, self.hidden_in_logs(variables))

    def test_expressions_are_compiled_once(self):
        config.set_config(self.request_id, {"SECURED_ENV_VARIABLES": "(A.*)"})
        secured_variables = config.get_secured_variables(self.request_id)
        self.assertIs(secured_variables, config.get_secured_variables(self.request_id))
        # A configuration changed during the run is used
        config.set_value(self.request_id, "SECURED_ENV_VARIABLES", "(B.*)")
        self.assertIsNot(
            secured_variables, config.get_secured_variables(self.request_id)
        )

    def test_secret_values(self):
        config.set_config(
            self.request_id,
            {
                "NPM_TOKEN": "npm_0123456789",
                "HTTPS_PROXY": "http://user:" + "proxy-password-1@proxy.test:3128",
                "DEPLOY_KEY": PRIVATE_KEY,
                # Can be in any text without being a secret
                "CI_REGISTRY_USERNAME": "gitlab-ci-token-1",
                "PWD": "/builds/project/1",
                "AUTH_SERVICE": "auth-service",
                "TOKEN_ENABLED": "true",
                "KUBECONFIG": os.path.abspath(__file__),
                "VISIBLE": "visible-value-1",
            },
        )
        self.assertEqual(
            {"npm_0123456789", "proxy-password-1", "line-of-key-1"},
            {*config.list_secret_values(self.request_id)},
        )

    def test_url_credentials_are_not_logged_by_api_providers(self):
        url = f"http://{USER}api.test/push"
        with (
            mock.patch("requests.post", side_effect=OSError("refused")),
            self.assertLogs(level="WARNING") as logs,
        ):
            sent = ApiProvider(self.request_id).post_json(url, {}, {}, "test")
        self.assertFalse(sent)
        self.assertIn("http://api.test/push", "".join(logs.output))
        self.assertNotIn("s3cr3t", "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
