#!/usr/bin/env python3
# flake8: noqa: E501
"""
LLM Advisor for MegaLinter
Provides AI-powered hints for fixing linter errors using various LLM providers
"""

import logging
import threading
from typing import Any, Dict, Optional

from megalinter import config, logger
from megalinter.llm_provider.llm_provider import LLMProvider
from megalinter.llm_provider.llm_provider_factory import LLMProviderFactory

MAX_COMMANDS_IN_PROMPT = 5

# Only the beginning of a text is sent: searching secrets in all of it would take seconds
# per MB. The end of what is searched is dropped, as a secret can be cut there: it must be
# longer than the longest secrets (private keys)
MAX_SEARCHED_LENGTH = 100000
DROPPED_END_LENGTH = 20000

# Provider of each run, shared by the linters running in parallel threads: loading a
# local model is slow and uses a lot of memory. None when the provider failed to load
_run_providers: Dict[Optional[str], Optional[LLMProvider]] = {}
_run_providers_lock = threading.Lock()


def get_run_provider(
    provider_name: str, request_id: Optional[str] = None
) -> Optional[LLMProvider]:
    with _run_providers_lock:
        if request_id not in _run_providers:
            provider = LLMProviderFactory.create_provider(provider_name, request_id)
            if provider is None:
                logging.error(
                    f"[LLM Advisor] Failed to create provider: {provider_name}. "
                    "There will be no fix suggestions in this run"
                )
            _run_providers[request_id] = provider
        return _run_providers[request_id]


# Registered into config so that config.delete() drops the provider (and its model) at
# the end of the run: in server mode the process is long-lived and handles many runs
def clear_run_providers(request_id=None):
    if request_id is None:
        _run_providers.clear()
    else:
        _run_providers.pop(request_id, None)


config.register_cache_cleaner(clear_run_providers)


class LLMAdvisor:

    def __init__(self, request_id: Optional[str] = None):
        self.request_id = request_id
        self.enabled = False
        self.provider: Optional[LLMProvider] = None
        self.provider_name = None
        self.model_name = None
        self.advisor_level = "ERROR"  # Always set, even if disabled
        self.enable_linters: list[str] = []
        self.disable_linters: list[str] = []

        # Load configuration. The provider is loaded only once a linter needs it
        self._load_config()

    def _load_config(self):
        self.advisor_level = config.get(
            self.request_id, "LLM_ADVISOR_LEVEL", "ERROR"
        ).upper()
        self.enable_linters = []
        self.disable_linters = []
        self.enabled = (
            config.get(self.request_id, "LLM_ADVISOR_ENABLED", "false").lower()
            == "true"
        )

        if not self.enabled:
            return

        self.provider_name = config.get(
            self.request_id, "LLM_PROVIDER", "openai"
        ).lower()

        # Allow test override for API key check
        if (
            config.get(self.request_id, "LLM_TEST_API_KEY_PRESENT", "false").lower()
            == "true"
        ):
            api_key_present = True
        else:
            supported_providers_api_keys = (
                LLMProviderFactory.get_supported_providers_api_key_var_names()
            )
            # Local models need no API key
            api_key_present = self.provider_name in ["ollama", "huggingface"] or any(
                config.get(self.request_id, key, None)
                for key in supported_providers_api_keys
            )
        if not api_key_present:
            self.enabled = False
            return

        # Validate advisor level
        if self.advisor_level not in ["ERROR", "WARNING"]:
            logging.warning(
                f"Invalid LLM_ADVISOR_LEVEL '{self.advisor_level}'. Using 'ERROR' as default."
            )
            self.advisor_level = "ERROR"

        # Load linter-specific enable/disable lists
        self.enable_linters = config.get_list(
            self.request_id, "LLM_ADVISOR_ENABLE_LINTERS", []
        )
        self.disable_linters = config.get_list(
            self.request_id, "LLM_ADVISOR_DISABLE_LINTERS", []
        )

    def _initialize_provider(self):
        self.provider = get_run_provider(self.provider_name, self.request_id)
        if self.provider is None:
            self.enabled = False
            return
        self.model_name = (
            self.provider.get_config_value("model_name")
            or self.provider.get_default_model()
        )
        logging.debug(
            f"[LLM Advisor] LLM Advisor initialized with {self.provider_name} ("
            f"{self.model_name})"
        )

    # Loads the provider on first use: call should_analyze_linter first
    def is_available(self) -> bool:
        if self.enabled and self.provider is None:
            self._initialize_provider()
        return (
            self.enabled and self.provider is not None and self.provider.is_available()
        )

    def get_supported_providers(self) -> Dict[str, str]:
        return LLMProviderFactory.get_supported_providers()

    def get_fix_suggestions(
        self, linter: Any, linter_output: str
    ) -> Optional[dict[str, Any]]:
        if not self.is_available():
            return None
        return self._get_suggestion_from_raw_output(linter, linter_output)

    def _get_suggestion_from_raw_output(
        self, linter: Any, linter_output: str
    ) -> Optional[dict[str, Any]]:
        try:
            # Build a prompt for analyzing the raw output
            prompt = self._build_raw_output_prompt(linter, linter_output)
            system_prompt = self._get_system_prompt()

            # Get response from LLM provider
            if self.provider is None:
                return None
            suggestion_text = self.provider.invoke(prompt, system_prompt)

            return {
                "provider": self.provider_name,
                "model": self.model_name,
                "linter": linter.name,
                "text": suggestion_text.strip(),
            }

        except Exception as e:
            logging.warning(f"Failed to get suggestion from raw output: {str(e)}")
            return None

    def _get_system_prompt(self) -> str:
        return """You are an expert code reviewer and linter error analyst. Your job is to help developers understand and fix linting errors in their code. Linters have been run by MegaLinter.

For each error, provide:
1. A clear explanation of what the error means
2. Why this error occurs
3. Specific, actionable steps to fix it
4. If applicable, a code example showing the fix

Keep your responses concise but comprehensive. Focus on practical solutions that developers can immediately apply.

Your response must not exceed 1000 characters, so prioritize the most critical issues and solutions. If there are multiple errors, focus on the most common or critical ones first."""

    @staticmethod
    def _hide_secrets(text: str) -> str:
        if len(text) <= MAX_SEARCHED_LENGTH:
            return logger.sanitize_string(text, force=True)
        searched_text = logger.sanitize_string(text[:MAX_SEARCHED_LENGTH], force=True)
        return searched_text[:-DROPPED_END_LENGTH]

    def _build_raw_output_prompt(self, linter: Any, linter_output: str) -> str:
        # The output of the formatters is displayed as is: secrets must not leave this
        # computer. Before truncating: a secret cut in the middle is not recognized
        linter_output = self._hide_secrets(linter_output)
        # Truncate long output to avoid token limits
        max_output_length = 10000
        if len(linter_output) > max_output_length:
            linter_output = (
                linter_output[:max_output_length] + "\n\n(Output truncated...)"
            )
        commands_part = []
        # One command per file in file lint mode: they are nearly the same
        command_log = getattr(linter, "lint_command_log", [])
        commands = [
            self._hide_secrets(command)
            for command in command_log[:MAX_COMMANDS_IN_PROMPT]
        ]
        if len(commands) == 1:
            commands_part += ["Command used to run the linter:"]
        elif len(commands) > 1:
            commands_part += ["Commands used to run the linter:"]
        for command in commands:
            end = "" if len(command) < 250 else "...(truncated)"
            commands_part += [f"`{command[:250]}{end}`"]
        if len(command_log) > len(commands):
            commands_part += [f"...and {len(command_log) - len(commands)} more"]
        prompt_parts = [f"Linter: {linter.linter_name}", ""]
        prompt_parts += commands_part
        prompt_parts += [
            "",
            "Raw linter output:",
            "```",
            linter_output.strip(),
            "```",
            "",
            "Please analyze this linter output and provide:",
            "1. A summary of the main issues found",
            "2. General advice on how to fix the most common/critical issues",
            "",
            "Stay concise, and focus on the most actionable and important suggestions.",
        ]

        return "\n".join(prompt_parts)

    def should_analyze_linter(self, linter) -> bool:
        if not self.enabled:
            return False

        # Check linter-specific enable/disable lists first
        # If both are set, enable list wins
        if len(self.enable_linters) > 0:
            if linter.name not in self.enable_linters:
                return False
        elif len(self.disable_linters) > 0:
            if linter.name in self.disable_linters:
                return False

        # Check if linter has any issues to analyze
        has_errors_or_warnings = (
            linter.number_errors > 0 or linter.total_number_warnings > 0
        )

        if not has_errors_or_warnings:
            return False

        # Determine if this is an error linter (blocking) or warning linter (non-blocking)
        is_error_linter = linter.return_code != 0
        is_warning_linter = linter.return_code == 0 and has_errors_or_warnings

        # Always analyze error linters (blocking linters)
        if is_error_linter:
            return True

        # Only analyze warning linters (non-blocking) if level is set to WARNING
        if self.advisor_level == "WARNING" and is_warning_linter:
            return True

        return False
