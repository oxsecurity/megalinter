#!/usr/bin/env python3
"""
Integration test for LLM Advisor with MegaLinter reporting
"""

import os
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from megalinter import config
from megalinter.llm_advisor import (
    DROPPED_END_LENGTH,
    MAX_SEARCHED_LENGTH,
    LLMAdvisor,
    clear_run_providers,
)

# Add megalinter to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


class TestLLMAdvisorIntegration(unittest.TestCase):
    def setUp(self):
        clear_run_providers()
        self.addCleanup(clear_run_providers)

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_llm_advisor_initialization(self, mock_create_provider, mock_config):

        # Mock configuration
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_MODEL_NAME": "gpt-3.5-turbo",
            "LLM_MAX_TOKENS": "1000",
            "LLM_TEMPERATURE": "0.1",
            "OPENAI_API_KEY": "test-key",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        self.assertTrue(advisor.enabled)
        self.assertTrue(advisor.is_available())
        self.assertEqual(advisor.provider_name, "openai")
        self.assertEqual(advisor.model_name, "gpt-3.5-turbo")
        self.assertIsNotNone(advisor.provider)

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_ai_suggestions_with_linter_output(self, mock_create_provider, mock_config):

        # Mock configuration
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_provider.invoke.return_value = (
            "Remove the unused import statement to clean up your code"
        )
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        # Create mock linter object
        mock_linter = Mock()
        mock_linter.name = "PYTHON_FLAKE8"
        mock_linter.linter_name = "flake8"
        mock_linter.lint_command_log = ["flake8 test.py"]

        # Test with real linter output
        linter_output = "test.py:10:5: F401 'os' imported but unused\nfile.py:20:1: E302 expected 2 blank lines"
        result = advisor.get_fix_suggestions(mock_linter, linter_output)

        # Verify result structure
        self.assertIsNotNone(result)
        self.assertEqual(result["provider"], "openai")
        self.assertEqual(result["model"], "gpt-3.5-turbo")
        self.assertEqual(result["linter"], "PYTHON_FLAKE8")
        self.assertIn("Remove the unused import", result["text"])

        # Verify provider was called correctly
        mock_provider.invoke.assert_called_once()
        call_args = mock_provider.invoke.call_args
        self.assertIn("flake8", call_args[0][0])  # prompt contains linter name
        self.assertIn("F401", call_args[0][0])  # prompt contains the error

    def test_raw_output_processing(self):

        linter_output = """test.py:10:5: F401 'os' imported but unused
style.css:23:12: block-no-empty Unexpected empty block
script.js:8:1: no-undef 'console' is not defined"""

        # Test that the advisor can process raw output
        with patch("megalinter.config.get") as mock_config:
            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "false",  # Disabled for this test
            }.get(key, default)

            advisor = LLMAdvisor()

            # Create mock linter object
            mock_linter = Mock()
            mock_linter.name = "TEST_LINTER"
            mock_linter.linter_name = "test_linter"
            mock_linter.lint_command_log = ["test_linter input.py"]

            # Should return None when disabled
            result = advisor.get_fix_suggestions(mock_linter, linter_output)
            self.assertIsNone(result)

    def test_disabled_when_advisor_disabled(self):

        with patch("megalinter.config.get") as mock_config:
            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "false",
            }.get(key, default)

            advisor = LLMAdvisor()
            self.assertFalse(advisor.is_available())

    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_api_key_needed_only_by_cloud_providers(self, mock_create_provider):
        for provider_name, expected in [
            ("ollama", True),
            ("huggingface", True),
            ("openai", False),
        ]:
            with (
                self.subTest(provider=provider_name),
                patch("megalinter.config.get") as mock_config,
            ):
                mock_config.side_effect = lambda req_id, key, default: {
                    "LLM_ADVISOR_ENABLED": "true",
                    "LLM_PROVIDER": provider_name,
                }.get(key, default)
                self.assertEqual(expected, LLMAdvisor("test-request").enabled)

    @patch("megalinter.config.get")
    def test_ai_suggestions_not_available_when_disabled(self, mock_config):

        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "false"
        }.get(key, default)

        advisor = LLMAdvisor()

        # Create mock linter object
        mock_linter = Mock()
        mock_linter.name = "PYTHON_FLAKE8"
        mock_linter.linter_name = "flake8"
        mock_linter.lint_command_log = ["flake8 test.py"]

        # Test with linter output
        linter_output = "test.py:10:5: F401 'os' imported but unused"
        result = advisor.get_fix_suggestions(mock_linter, linter_output)

        # Should return None when disabled
        self.assertIsNone(result)

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_get_fix_suggestions_data_structure(
        self, mock_create_provider, mock_config
    ):

        # Mock configuration
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_provider.invoke.return_value = (
            "Remove unused imports to clean up your code"
        )
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        # Create mock linter object
        mock_linter = Mock()
        mock_linter.name = "PYTHON_FLAKE8"
        mock_linter.linter_name = "flake8"
        mock_linter.lint_command_log = ["flake8 test.py"]

        # Test getting suggestions
        result = advisor.get_fix_suggestions(
            mock_linter, "test.py:1:1: F401 'os' imported but unused"
        )

        # Verify data structure
        self.assertIsNotNone(result)
        self.assertEqual(result["provider"], "openai")
        self.assertEqual(result["model"], "gpt-3.5-turbo")
        self.assertEqual(result["linter"], "PYTHON_FLAKE8")
        self.assertIn("Remove unused imports", result["text"])

    @patch("megalinter.config.get")
    def test_disabled_advisor_returns_proper_structure(self, mock_config):

        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "false"
        }.get(key, default)

        advisor = LLMAdvisor()

        # Create mock linter object
        mock_linter = Mock()
        mock_linter.name = "PYTHON_FLAKE8"
        mock_linter.linter_name = "flake8"
        mock_linter.lint_command_log = ["flake8 test.py"]

        result = advisor.get_fix_suggestions(
            mock_linter, "test.py:1:1: F401 'os' imported but unused"
        )

        self.assertIsNone(result)

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_prompt_building_with_various_linter_outputs(
        self, mock_create_provider, mock_config
    ):

        # Mock configuration
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_provider.invoke.return_value = "Test suggestion"
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        # Test with different linter outputs
        test_cases = [
            (
                "PYTHON_PYLINT",
                "pylint",
                "module.py:1:0: C0111: Missing module docstring (missing-docstring)",
            ),
            ("PYTHON_FLAKE8", "flake8", "test.py:10:5: F401 'os' imported but unused"),
            (
                "JAVASCRIPT_ESLINT",
                "eslint",
                "file.js:15:1: error no-unused-vars 'variable' is defined but never used",
            ),
        ]

        for linter_key, linter_name, linter_output in test_cases:
            with self.subTest(linter=linter_name):
                # Create mock linter object
                mock_linter = Mock()
                mock_linter.name = linter_key
                mock_linter.linter_name = linter_name
                mock_linter.lint_command_log = [f"{linter_name} input.py"]

                result = advisor.get_fix_suggestions(mock_linter, linter_output)

                # Verify the provider was called
                mock_provider.invoke.assert_called()
                call_args = mock_provider.invoke.call_args
                prompt = call_args[0][0]

                # Verify prompt contains expected elements
                self.assertIn(linter_name, prompt)
                self.assertIn(linter_output, prompt)
                self.assertIn("Raw linter output:", prompt)

                # Verify result structure
                self.assertIsNotNone(result)
                self.assertEqual(result["linter"], linter_key)
                self.assertEqual(result["provider"], "openai")
                self.assertEqual(result["model"], "gpt-3.5-turbo")
                self.assertEqual(result["text"], "Test suggestion")

        # Verify the provider was called for each test case
        self.assertEqual(mock_provider.invoke.call_count, len(test_cases))

    def test_prompt_has_a_limited_number_of_commands(self):
        mock_linter = Mock()
        mock_linter.linter_name = "shellcheck"
        mock_linter.lint_command_log = [f"shellcheck {i}.sh" for i in range(5000)]
        config.set_config("commands-request", {})
        self.addCleanup(config.delete, "commands-request")
        advisor = LLMAdvisor("commands-request")
        prompt = advisor._build_raw_output_prompt(mock_linter, "error")
        self.assertIn("`shellcheck 4.sh`\n...and 4995 more\n", prompt)
        self.assertNotIn("shellcheck 5.sh", prompt)

    # The output of the formatters is not sanitized by MegaLinter: it can contain source code.
    # The variable is about the logs: it must not let secrets reach the provider
    @patch.dict(os.environ, {"SKIP_LINTER_OUTPUT_SANITIZATION": "true"})
    def test_secrets_are_not_sent_to_the_provider(self):
        # Built here: the linters of the repository would report a token written as is
        token = "ghp_" + "x7Kd92LmQp4RtVw8" + "Zb3NcYh6JfGs1Ae5UoTi"
        mock_linter = Mock()
        mock_linter.linter_name = "black"
        config.set_config("secrets-request", {})
        self.addCleanup(config.delete, "secrets-request")
        advisor = LLMAdvisor("secrets-request")
        for label, commands, output in [
            ("output", ["black --diff a.py"], f"-token = '{token}'"),
            ("command", [f"black --token {token} a.py"], "would reformat a.py"),
            ("commands", ["black a.py", f"black --token {token}"], "error"),
            ("truncated output", ["black a.py"], "a " * 4990 + f"'{token}'"),
            ("truncated command", ["b " * 115 + f"'{token}'"], "error"),
        ]:
            with self.subTest(label):
                mock_linter.lint_command_log = commands
                prompt = advisor._build_raw_output_prompt(mock_linter, output)
                self.assertNotIn(token[:12], prompt)
                self.assertIn("HIDDEN_BY_MEGALINTER"[:8], prompt)

    # Hiding long secrets brings the end of the searched text into the prompt
    def test_secret_cut_at_the_end_of_the_searched_text(self):
        kind = "RSA PRIVATE" + " KEY-----"
        key = f"-----BEGIN {kind}\n" + "Ab3dEf7h" * 1500 + f"\n-----END {kind}\n"
        output = key * 10
        self.assertGreater(len(output), MAX_SEARCHED_LENGTH)
        self.assertNotEqual(MAX_SEARCHED_LENGTH % len(key), 0)
        self.assertNotIn("Ab3dEf7h", LLMAdvisor._hide_secrets(output))

    def test_only_the_beginning_of_a_long_output_is_searched(self):
        with patch("megalinter.logger.find_secrets", return_value=([], [])) as find:
            hidden = LLMAdvisor._hide_secrets("a " * 2000000)
        self.assertEqual(len(find.call_args.args[0]), MAX_SEARCHED_LENGTH)
        self.assertEqual(len(hidden), MAX_SEARCHED_LENGTH - DROPPED_END_LENGTH)

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_llm_advisor_level_error_default(self, mock_create_provider, mock_config):

        # Mock configuration - no LLM_ADVISOR_LEVEL specified
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        self.assertEqual(advisor.advisor_level, "ERROR")

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_llm_advisor_level_warning(self, mock_create_provider, mock_config):

        # Mock configuration with WARNING level
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_ADVISOR_LEVEL": "WARNING",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        self.assertEqual(advisor.advisor_level, "WARNING")

    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_llm_advisor_level_invalid_fallback(
        self, mock_create_provider, mock_config
    ):

        # Mock configuration with invalid level
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_ADVISOR_LEVEL": "INVALID",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock provider
        mock_provider = Mock()
        mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
        mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
        mock_provider.is_available.return_value = True
        mock_create_provider.return_value = mock_provider

        advisor = LLMAdvisor("test-request")

        self.assertEqual(advisor.advisor_level, "ERROR")

    @patch("megalinter.config.get_list")
    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_should_analyze_linter_error_level(
        self, mock_create_provider, mock_config, mock_config_list
    ):

        mock_config_list.side_effect = lambda req_id, key, default: []

        # Mock linter with errors (blocking - return_code != 0)
        mock_linter_errors = Mock()
        mock_linter_errors.number_errors = 2
        mock_linter_errors.total_number_warnings = 0
        mock_linter_errors.return_code = 1  # Blocking

        # Mock linter with warnings only (non-blocking - return_code == 0)
        mock_linter_warnings = Mock()
        mock_linter_warnings.number_errors = 0
        mock_linter_warnings.total_number_warnings = 3
        mock_linter_warnings.return_code = 0  # Non-blocking

        # Mock linter with both errors and warnings (blocking)
        mock_linter_both = Mock()
        mock_linter_both.number_errors = 1
        mock_linter_both.total_number_warnings = 2
        mock_linter_both.return_code = 1  # Blocking

        # Mock linter with ignored/non-blocking errors
        mock_linter_ignored_errors = Mock()
        mock_linter_ignored_errors.number_errors = 2
        mock_linter_ignored_errors.total_number_warnings = 0
        mock_linter_ignored_errors.return_code = 0  # Non-blocking (ignored errors)

        with patch("megalinter.config.get") as mock_config:
            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "false",  # Disabled for this test
                "LLM_ADVISOR_LEVEL": "ERROR",
            }.get(key, default)

            advisor = LLMAdvisor()
            advisor.advisor_level = "ERROR"  # Set manually since provider is disabled

            # Should not analyze any linters when disabled
            self.assertFalse(advisor.should_analyze_linter(mock_linter_errors))
            self.assertFalse(advisor.should_analyze_linter(mock_linter_warnings))
            self.assertFalse(advisor.should_analyze_linter(mock_linter_both))
            self.assertFalse(advisor.should_analyze_linter(mock_linter_ignored_errors))

        # Test with enabled advisor
        with (
            patch("megalinter.config.get") as mock_config,
            patch(
                "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
            ) as mock_create_provider,
        ):

            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": "openai",
                "LLM_ADVISOR_LEVEL": "ERROR",
                "LLM_TEST_API_KEY_PRESENT": "true",
            }.get(key, default)

            # Mock provider
            mock_provider = Mock()
            mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
            mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
            mock_provider.is_available.return_value = True
            mock_create_provider.return_value = mock_provider

            advisor = LLMAdvisor("test-request")

            # Should analyze only blocking linters (return_code != 0)
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_errors)
            )  # Blocking errors
            self.assertFalse(
                advisor.should_analyze_linter(mock_linter_warnings)
            )  # Non-blocking warnings
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_both)
            )  # Blocking errors+warnings
            self.assertFalse(
                advisor.should_analyze_linter(mock_linter_ignored_errors)
            )  # Non-blocking ignored errors

    @patch("megalinter.config.get_list")
    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_should_analyze_linter_warning_level(
        self, mock_create_provider, mock_config, mock_config_list
    ):

        mock_config_list.side_effect = lambda req_id, key, default: []
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_ADVISOR_LEVEL": "WARNING",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock linter with errors (blocking)
        mock_linter_errors = Mock()
        mock_linter_errors.number_errors = 2
        mock_linter_errors.total_number_warnings = 0
        mock_linter_errors.return_code = 1  # Blocking

        # Mock linter with warnings only (non-blocking)
        mock_linter_warnings = Mock()
        mock_linter_warnings.number_errors = 0
        mock_linter_warnings.total_number_warnings = 3
        mock_linter_warnings.return_code = 0  # Non-blocking

        # Mock linter with both errors and warnings (blocking)
        mock_linter_both = Mock()
        mock_linter_both.number_errors = 1
        mock_linter_both.total_number_warnings = 2
        mock_linter_both.return_code = 1  # Blocking

        # Mock linter with ignored/non-blocking errors
        mock_linter_ignored_errors = Mock()
        mock_linter_ignored_errors.number_errors = 2
        mock_linter_ignored_errors.total_number_warnings = 0
        mock_linter_ignored_errors.return_code = 0  # Non-blocking (ignored errors)

        # Mock linter with no issues
        mock_linter_clean = Mock()
        mock_linter_clean.number_errors = 0
        mock_linter_clean.total_number_warnings = 0
        mock_linter_clean.return_code = 0

        with (
            patch("megalinter.config.get") as mock_config,
            patch(
                "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
            ) as mock_create_provider,
        ):

            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": "openai",
                "LLM_ADVISOR_LEVEL": "WARNING",
                "LLM_TEST_API_KEY_PRESENT": "true",
            }.get(key, default)

            # Mock provider
            mock_provider = Mock()
            mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
            mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
            mock_provider.is_available.return_value = True
            mock_create_provider.return_value = mock_provider

            advisor = LLMAdvisor("test-request")

            # Should analyze both blocking and non-blocking linters
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_errors)
            )  # Blocking errors
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_warnings)
            )  # Non-blocking warnings
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_both)
            )  # Blocking errors+warnings
            self.assertTrue(
                advisor.should_analyze_linter(mock_linter_ignored_errors)
            )  # Non-blocking ignored errors
            self.assertFalse(
                advisor.should_analyze_linter(mock_linter_clean)
            )  # No issues

    @patch("megalinter.config.get_list")
    @patch("megalinter.config.get")
    @patch(
        "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
    )
    def test_should_analyze_linter_blocking_vs_nonblocking(
        self, mock_create_provider, mock_config, mock_config_list
    ):
        mock_config_list.side_effect = lambda req_id, key, default: []
        mock_config.side_effect = lambda req_id, key, default: {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "openai",
            "LLM_ADVISOR_LEVEL": "ERROR",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }.get(key, default)

        # Mock a linter with errors that are blocking the build
        mock_blocking_linter = Mock()
        mock_blocking_linter.number_errors = 5
        mock_blocking_linter.total_number_warnings = 2
        mock_blocking_linter.return_code = 1  # Blocking (build fails)

        # Mock a linter with errors that are ignored/non-blocking
        mock_nonblocking_linter = Mock()
        mock_nonblocking_linter.number_errors = 3
        mock_nonblocking_linter.total_number_warnings = 1
        mock_nonblocking_linter.return_code = 0  # Non-blocking (errors ignored)

        # Mock a linter with only warnings (non-blocking)
        mock_warning_linter = Mock()
        mock_warning_linter.number_errors = 0
        mock_warning_linter.total_number_warnings = 4
        mock_warning_linter.return_code = 0  # Non-blocking

        with (
            patch("megalinter.config.get") as mock_config,
            patch(
                "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
            ) as mock_create_provider,
        ):

            # Test ERROR level
            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": "openai",
                "LLM_ADVISOR_LEVEL": "ERROR",
                "LLM_TEST_API_KEY_PRESENT": "true",
            }.get(key, default)

            # Mock provider
            mock_provider = Mock()
            mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
            mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
            mock_provider.is_available.return_value = True
            mock_create_provider.return_value = mock_provider

            advisor = LLMAdvisor("test-request")

            # ERROR level: Only blocking linters should be analyzed
            self.assertTrue(advisor.should_analyze_linter(mock_blocking_linter))
            self.assertFalse(advisor.should_analyze_linter(mock_nonblocking_linter))
            self.assertFalse(advisor.should_analyze_linter(mock_warning_linter))

        with (
            patch("megalinter.config.get") as mock_config,
            patch(
                "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
            ) as mock_create_provider,
        ):

            # Test WARNING level
            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": "openai",
                "LLM_ADVISOR_LEVEL": "WARNING",
                "LLM_TEST_API_KEY_PRESENT": "true",
            }.get(key, default)

            # Mock provider
            mock_provider = Mock()
            mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
            mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
            mock_provider.is_available.return_value = True
            mock_create_provider.return_value = mock_provider

            advisor = LLMAdvisor("test-request")

            # WARNING level: Both blocking and non-blocking linters should be analyzed
            self.assertTrue(advisor.should_analyze_linter(mock_blocking_linter))
            self.assertTrue(advisor.should_analyze_linter(mock_nonblocking_linter))
            self.assertTrue(advisor.should_analyze_linter(mock_warning_linter))

    def test_linter_enable_disable_lists_with_no_issues(self):

        # Mock linter with no issues
        mock_linter_clean = Mock()
        mock_linter_clean.name = "JAVASCRIPT_ESLINT"
        mock_linter_clean.number_errors = 0
        mock_linter_clean.total_number_warnings = 0
        mock_linter_clean.return_code = 0

        with (
            patch("megalinter.config.get") as mock_config,
            patch("megalinter.config.get_list") as mock_config_list,
            patch(
                "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
            ) as mock_create_provider,
        ):

            mock_config.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_PROVIDER": "openai",
                "LLM_ADVISOR_LEVEL": "ERROR",
            }.get(key, default)

            mock_config_list.side_effect = lambda req_id, key, default: {
                "LLM_ADVISOR_ENABLE_LINTERS": ["JAVASCRIPT_ESLINT"],
                "LLM_ADVISOR_DISABLE_LINTERS": [],
            }.get(key, default)

            # Mock provider
            mock_provider = Mock()
            mock_provider.get_config_value.return_value = "gpt-3.5-turbo"
            mock_provider.get_default_model.return_value = "gpt-3.5-turbo"
            mock_provider.is_available.return_value = True
            mock_create_provider.return_value = mock_provider

            advisor = LLMAdvisor("test-request")

            # Should not analyze linter with no issues, even if enabled
            self.assertFalse(advisor.should_analyze_linter(mock_linter_clean))


class TestRunProvider(unittest.TestCase):
    THREADS_NUMBER = 8

    def setUp(self):
        clear_run_providers()
        self.addCleanup(clear_run_providers)
        env = {
            "LLM_ADVISOR_ENABLED": "true",
            "LLM_PROVIDER": "huggingface",
            "LLM_TEST_API_KEY_PRESENT": "true",
        }
        config_patch = patch(
            "megalinter.config.get",
            side_effect=lambda request_id, key, default=None: env.get(key, default),
        )
        config_patch.start()
        self.addCleanup(config_patch.stop)
        self.provider = Mock()
        self.provider.get_config_value.return_value = "gpt2"
        self.provider.is_available.return_value = True
        self.provider.invoke.return_value = "Remove the unused import"
        create_provider_patch = patch(
            "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider"
        )
        self.create_provider = create_provider_patch.start()
        self.create_provider.side_effect = self.load_slowly
        self.addCleanup(create_provider_patch.stop)

    # Lets the other threads ask for the provider while it is loading
    def load_slowly(self, provider_name, request_id):
        time.sleep(0.1)
        return self.provider

    def make_linter(self, number_errors):
        linter = Mock()
        linter.name = "PYTHON_FLAKE8"
        linter.linter_name = "flake8"
        linter.lint_command_log = ["flake8 test.py"]
        linter.number_errors = number_errors
        linter.total_number_warnings = 0
        linter.return_code = 1 if number_errors > 0 else 0
        return linter

    # Each linter creates its own advisor in its own thread
    def run_failing_linters(self):
        start = threading.Barrier(self.THREADS_NUMBER)
        suggestions = []

        def run_linter():
            linter = self.make_linter(number_errors=1)
            start.wait()
            advisor = LLMAdvisor("test-request")
            if advisor.should_analyze_linter(linter):
                suggestions.append(advisor.get_fix_suggestions(linter, "F401 unused"))

        threads = [
            threading.Thread(target=run_linter) for _ in range(self.THREADS_NUMBER)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(suggestions), self.THREADS_NUMBER)
        return suggestions

    def test_provider_not_loaded_without_errors(self):
        advisor = LLMAdvisor("test-request")
        self.assertFalse(advisor.should_analyze_linter(self.make_linter(0)))
        self.create_provider.assert_not_called()

    def test_provider_loaded_once_for_parallel_linters(self):
        suggestions = self.run_failing_linters()
        self.create_provider.assert_called_once_with("huggingface", "test-request")
        for suggestion in suggestions:
            self.assertEqual(suggestion["text"], "Remove the unused import")
            self.assertEqual(suggestion["model"], "gpt2")

    def test_load_failure_logged_once(self):
        self.provider = None
        with self.assertLogs(level="ERROR") as logs:
            suggestions = self.run_failing_linters()
        self.create_provider.assert_called_once()
        self.assertEqual(suggestions, [None] * self.THREADS_NUMBER)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("Failed to create provider: huggingface", logs.output[0])

    def test_provider_dropped_with_the_run_config(self):
        self.assertTrue(LLMAdvisor("test-request").is_available())
        config.clear_registered_caches("other-request")
        self.assertTrue(LLMAdvisor("test-request").is_available())
        self.create_provider.assert_called_once()
        config.clear_registered_caches("test-request")
        self.assertTrue(LLMAdvisor("test-request").is_available())
        self.assertEqual(self.create_provider.call_count, 2)


if __name__ == "__main__":
    unittest.main()
