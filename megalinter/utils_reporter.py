# flake8: noqa: E203
import http.client
import json
import logging
import os
import re

from megalinter import ci_providers, config, remote_fetch, request_url, utils
from megalinter.constants import (
    DEFAULT_RELEASE,
    ML_DOC_URL,
    ML_DOC_URL_BASE,
    ML_DOC_URL_DESCRIPTORS_ROOT,
    ML_REPO,
    ML_REPO_URL,
    ML_VERSION,
    NETWORK_TIMEOUT_SECONDS,
    OX_MARKDOWN_LINK,
)
from megalinter.flavor_factory import is_custom_flavor
from megalinter.utils_markdown import build_code_block, sanitize_untrusted_markdown

# Most severe first, used to sort linters with issues in reports
_ICON_SEVERITY_ORDER = {"❌": 0, "⚠️": 1, "☑️": 2, "✅": 3}


# Render an ascii table (first row = headers) as a list of console lines
def build_ascii_table(table_data, title=None, justify_columns=None):
    justify_columns = justify_columns or {}
    col_number = max(len(row) for row in table_data)
    widths = [0] * col_number
    for row in table_data:
        for col, cell in enumerate(row):
            widths[col] = max(widths[col], len(str(cell)))
    border = "+" + "+".join("-" * (width + 2) for width in widths) + "+"
    top_border = border
    if title:
        title_text = str(title)[: max(len(border) - 2, 0)]
        top_border = "+" + title_text + border[len(title_text) + 1 :]

    def render_row(row):
        cells = []
        for col in range(col_number):
            value = str(row[col]) if col < len(row) else ""
            if justify_columns.get(col) == "right":
                cells.append(" " + value.rjust(widths[col]) + " ")
            else:
                cells.append(" " + value.ljust(widths[col]) + " ")
        return "|" + "|".join(cells) + "|"

    lines = [top_border, render_row(table_data[0]), border]
    for row in table_data[1:]:
        lines.append(render_row(row))
    if len(table_data) > 1:
        lines.append(border)
    return lines


def build_markdown_summary(reporter_self, action_run_url="", max_total_chars=40000):
    markdown_summary_type = config.get(
        reporter_self.master.request_id,
        "REPORTERS_MARKDOWN_SUMMARY_TYPE",
        "table-sections",
    )
    action_run_url = config.get(
        reporter_self.master.request_id, "REPORTERS_ACTION_RUN_URL", action_run_url
    )
    if markdown_summary_type == "sections":
        return build_markdown_summary_sections(
            reporter_self, action_run_url, max_total_chars
        )
    elif markdown_summary_type == "sections-table":
        return build_markdown_summary_sections_table(
            reporter_self, action_run_url, max_total_chars
        )
    elif markdown_summary_type == "table-sections":
        return build_markdown_summary_table_sections(
            reporter_self, action_run_url, max_total_chars
        )
    elif markdown_summary_type == "table":
        return build_markdown_summary_table(reporter_self, action_run_url)
    else:
        raise ValueError(
            f"Invalid REPORTERS_MARKDOWN_SUMMARY_TYPE: {markdown_summary_type}. "
            "Valid values are 'sections', 'table-sections', 'sections-table', and 'table'."
        )


def _join_markdown_blocks(blocks) -> str:
    # Paragraphs separated by exactly one blank line, whatever line breaks each
    # block starts or ends with; empty blocks are skipped
    return (os.linesep * 2).join(
        block.strip("\r\n")
        for block in blocks
        if block is not None and block.strip() != ""
    ) + os.linesep


def build_markdown_summary_table(reporter_self, action_run_url=""):
    p_r_msg = _join_markdown_blocks(
        [
            build_markdown_summary_header(reporter_self, action_run_url),
            _build_table_content(
                reporter_self.master.linters, reporter_self, action_run_url
            ),
            build_markdown_summary_footer(reporter_self, action_run_url),
        ]
    )
    logging.debug("\n" + p_r_msg)
    return p_r_msg


def build_markdown_summary_sections(
    reporter_self, action_run_url="", max_total_chars=40000
):
    # Separate linters into two groups: those with issues and those that are OK
    linters_with_issues, linters_ok = _separate_linters_by_issues(
        reporter_self.master.linters
    )

    # Sort linters with issues by severity
    linters_with_issues.sort(key=_sort_linters_by_icon_severity)

    p_r_msg = _join_markdown_blocks(
        [
            build_markdown_summary_header(reporter_self, action_run_url),
            _build_sections_content(
                linters_with_issues,
                linters_ok,
                reporter_self,
                action_run_url,
                max_total_chars,
            ),
            build_markdown_summary_footer(reporter_self, action_run_url),
        ]
    )
    logging.debug("\n" + p_r_msg)
    return p_r_msg


def build_markdown_summary_header(reporter_self, action_run_url=""):
    status_icon = (
        "✅"
        if reporter_self.master.return_code == 0
        and reporter_self.master.status == "success"
        else "✅⚠️" if reporter_self.master.status == "warning" else "❌"
    )
    # Build status label
    if reporter_self.master.status == "warning":
        status_label = "Success with warnings"
    else:
        status_label = reporter_self.master.status.capitalize()
    return (
        f"## {status_icon} MegaLinter analysis: {status_label}"
        + os.linesep
        + os.linesep
    )


def get_linter_status_icon(linter):
    if linter.status == "success" and linter.return_code == 0:
        return "✅"
    if linter.return_code != 0:
        return "❌"
    # Non blocking: errors have been found but they did not make the run fail
    if linter.disable_errors_if_less_than is not None and linter.number_errors > 0:
        return "☑️"
    return "⚠️"


def get_linter_summary_data(linter, action_run_url=""):
    # Build linter status icon
    linter_status = get_linter_status_icon(linter)

    # Build linter documentation link
    linter_link = f"[{linter_display_name(linter)}]({get_linter_doc_url(linter)})"

    # Calculate files/fixes/errors/warnings
    nb_fixed_cell = str(linter.number_fixed) if linter.try_fix is True else ""

    if linter.cli_lint_mode == "project":
        found = "yes"
        nb_fixed_cell = "yes" if nb_fixed_cell != "" else nb_fixed_cell
        errors_cell = (
            log_link(f"{linter.total_number_errors}", action_run_url)
            if linter.number_errors > 0
            else "no"
        )
        warnings_cell = (
            log_link(f"{linter.total_number_warnings}", action_run_url)
            if linter.total_number_warnings > 0
            else "no"
        )
    else:
        found = str(len(linter.files))
        errors_cell = (
            log_link(f"{linter.total_number_errors}", action_run_url)
            if linter.number_errors > 0
            else linter.number_errors
        )
        warnings_cell = (
            log_link(f"{linter.total_number_warnings}", action_run_url)
            if linter.total_number_warnings > 0
            else linter.total_number_warnings
        )

    return {
        "status": linter_status,
        "descriptor_id": linter.descriptor_id,
        "linter_link": linter_link,
        "found": found,
        "nb_fixed_cell": nb_fixed_cell,
        "errors_cell": errors_cell,
        "max_errors_cell": (
            str(linter.disable_errors_if_less_than)
            if linter.disable_errors_if_less_than is not None
            else ""
        ),
        "warnings_cell": warnings_cell,
        "elapsed_time": (
            round(linter.elapsed_time_s, 2) if hasattr(linter, "elapsed_time_s") else 0
        ),
    }


def build_markdown_summary_footer(reporter_self, action_run_url=""):
    blocks = [reporter_self.master.result_message]

    user_notifications = build_user_notifications(reporter_self.master)
    if user_notifications:
        blocks += ["### Notices", *user_notifications]

    reports_link = log_link("MegaLinter artifacts", action_run_url)
    blocks.append(f"See detailed reports in {reports_link}")

    if reporter_self.master.validate_all_code_base is False:
        blocks.append(
            "_Set `VALIDATE_ALL_CODEBASE: true` in mega-linter.yml to validate "
            + "all sources, not only the diff_"
        )

    if reporter_self.master.flavor_suggestions is not None:
        blocks += _build_markdown_flavor_blocks(reporter_self)

    if reporter_self.master.native_suggestion is not None:
        blocks.append(_build_markdown_native_block(reporter_self))

    blocks += [
        _build_markdown_summary_promotion(reporter_self),
        config.get(
            reporter_self.master.request_id, "JOB_SUMMARY_ADDITIONAL_MARKDOWN", ""
        ),
    ]
    return _join_markdown_blocks(blocks)


# Invite Docker users who have not set up native mode yet to try it on their machine
def build_native_suggestion(request_id, native_mode):
    if (
        config.get(request_id, "NATIVE_SUGGESTIONS", "true") != "true"
        or native_mode is True
        or len(config.get_list(request_id, "NATIVE_LINTERS", [])) > 0
    ):
        return None
    return {
        "documentation": f"{ML_DOC_URL}/install-native/",
        "agent_plugin_documentation": f"{ML_DOC_URL}/agent-plugins/",
        "skill": "megalinter-setup",
    }


def build_native_suggestion_lines(suggestion):
    return [
        "Lint faster on your machine with MegaLinter native mode (beta, without Docker): "
        "only the linters you list in `NATIVE_LINTERS` are installed, and a run starts in seconds. "
        "(Skip this info by defining `NATIVE_SUGGESTIONS: false`)",
        *_build_native_suggestion_bullets(suggestion),
    ]


def _build_native_suggestion_bullets(suggestion, markdown=False):
    documentation = suggestion["documentation"]
    agent_plugin = (
        f"MegaLinter agent plugin ({suggestion['agent_plugin_documentation']})"
    )
    if markdown:
        documentation = f"[Native mode]({documentation})"
        agent_plugin = (
            f"[MegaLinter agent plugin]({suggestion['agent_plugin_documentation']})"
        )
    return [
        f"- Documentation: {documentation}",
        f"- With a coding agent: install the {agent_plugin}, "
        f"then ask your agent to set up native mode with the `{suggestion['skill']}` skill",
    ]


# Advice to build a custom flavor, shared by the console and the comments
def build_custom_flavor_suggestion(master):
    if is_custom_flavor():
        return None
    # The generator of custom flavors rejects the keys of plugin linters
    linters = ",".join(
        linter.name
        for linter in [*master.active_linters, *master.missing_flavor_linters]
        if linter.is_plugin is False
    )
    if not linters:
        return None
    # A flavor can lack linters on purpose: name the added ones, so that the reader
    # can remove them, and do not promise a faster run with more linters
    missing_linters = ", ".join(
        f"`{linter.name}`" for linter in master.missing_flavor_linters
    )
    return {
        "missing_linters_notice": (
            f"The list includes linters missing from your current flavor: {missing_linters}. "
            "Remove the ones you do not want."
            if missing_linters
            else None
        ),
        "agent_prompt": f"Create a MegaLinter custom flavor with these linters: {linters}",
        "command": f"npx mega-linter-runner@{ML_VERSION} --custom-flavor-setup "
        f"--custom-flavor-linters {linters}",
        "documentation": f"{ML_DOC_URL}/custom-flavors/",
        "agent_plugin_documentation": f"{ML_DOC_URL}/agent-plugins/",
    }


# Long advice is collapsed, so that it does not hide the results
def _build_collapsible_block(reporter_self, title, subtitle, lines):
    content = os.linesep.join(lines)
    if getattr(reporter_self, "markdown_supports_html_details", True):
        # Markdown is not rendered in a summary, and needs blank lines around it in details
        return os.linesep.join(
            [
                "<details>",
                f"<summary><b>{title}</b>{subtitle}</summary>",
                "",
                content,
                "",
                "</details>",
            ]
        )
    return f"**{title}**{subtitle}{os.linesep * 2}{content}"


def _build_markdown_flavor_blocks(reporter_self):
    master = reporter_self.master
    blocks = []
    flavor_lines = []
    for suggestion in master.flavor_suggestions:
        if "new_flavor_linter_names" in suggestion:
            continue
        build_version = config.get(None, "BUILD_VERSION", DEFAULT_RELEASE)
        action_version = DEFAULT_RELEASE if len(build_version) > 20 else build_version
        action_path = f"{ML_REPO}/flavors/{suggestion['flavor']}@{action_version}"
        flavor_lines.append(
            f"- [{action_path}]({ML_DOC_URL}/flavors/{suggestion['flavor']}/)"
            f" ({suggestion['linters_number']} linters)"
        )
    if flavor_lines:
        blocks.append(
            _build_collapsible_block(
                reporter_self,
                "Run faster with a smaller MegaLinter flavor",
                ": the same linters in a lighter Docker image",
                [
                    *flavor_lines,
                    "",
                    "Hide this advice with `FLAVOR_SUGGESTIONS: false`",
                ],
            )
        )

    custom_flavor = build_custom_flavor_suggestion(master)
    if custom_flavor is not None:
        missing_linters_notice = custom_flavor["missing_linters_notice"]
        blocks.append(
            _build_collapsible_block(
                reporter_self,
                (
                    "Run all the linters you need with a custom flavor"
                    if missing_linters_notice
                    else "Run faster with a custom flavor"
                ),
                ": a Docker image with only your linters",
                [
                    *([missing_linters_notice, ""] if missing_linters_notice else []),
                    "With the [MegaLinter agent plugin]"
                    f"({custom_flavor['agent_plugin_documentation']}), ask your coding agent:",
                    "",
                    "```text",
                    custom_flavor["agent_prompt"],
                    "```",
                    "",
                    "Without an agent, run this command **in a dedicated repository** "
                    "whose name contains `megalinter-custom-flavor`:",
                    "",
                    "```bash",
                    custom_flavor["command"],
                    "```",
                    "",
                    f"See [Custom flavors]({custom_flavor['documentation']}). "
                    "Hide this advice with `FLAVOR_SUGGESTIONS: false`",
                ],
            )
        )
    return blocks


def _build_markdown_native_block(reporter_self):
    return _build_collapsible_block(
        reporter_self,
        "Lint faster on your machine with native mode",
        " (beta, without Docker)",
        [
            "Only the linters you list in `NATIVE_LINTERS` are installed, and a run starts in seconds.",
            "",
            *_build_native_suggestion_bullets(
                reporter_self.master.native_suggestion, markdown=True
            ),
            "",
            "Hide this advice with `NATIVE_SUGGESTIONS: false`",
        ],
    )


def is_star_message_enabled(request_id) -> bool:
    return config.get(request_id, "SHOW_STAR_MESSAGE", "true") == "true"


# Invitation to star the repository, saying first what this run did for the reader.
# Nothing may be given in exchange for a star, and it must stay one line inside the
# reports: GitHub forbids rewarded stars and unsolicited bulk promotion
def build_star_message(master, markdown=False):
    if not is_star_message_enabled(master.request_id):
        return None
    linters = [linter for linter in master.linters if linter.is_active is True]
    if not linters:
        return None
    errors = sum(
        linter.total_number_errors for linter in linters if linter.number_errors > 0
    )
    # Files changed during this run: the "fixed" results of the linters also hold the files
    # with changes not committed before it, and miss the fixes of the project lint mode
    fixed_files = (
        master.updated_sources_files
        if any(linter.try_fix is True for linter in linters)
        else []
    )
    if errors > 0:
        result = f"MegaLinter caught {errors} {'error' if errors == 1 else 'errors'} for you."
    elif fixed_files:
        files = "file" if len(fixed_files) == 1 else "files"
        result = f"MegaLinter fixed {len(fixed_files)} {files} for you."
    else:
        checked = "linter" if len(linters) == 1 else "linters"
        result = f"{len(linters)} {checked} just checked your code."
    if markdown:
        return (
            f"⭐ **{result}** Useful? [Star it on GitHub]({ML_REPO_URL}), "
            "it helps other teams discover it."
        )
    return (
        f"⭐ {result} Useful? Star it on GitHub: {ML_REPO_URL} , "
        "it helps other teams discover it. (Hide with SHOW_STAR_MESSAGE: false)"
    )


def _build_markdown_summary_promotion(reporter_self) -> str:
    if (
        config.get(
            reporter_self.master.request_id, "REPORTERS_MARKDOWN_TYPE", "advanced"
        )
        == "simple"
    ):
        ox_mention = (
            f"[MegaLinter]({ML_DOC_URL_BASE}) is brought to you by "
            "[OX Security](https://www.ox.security/?ref=megalinter)."
        )
    else:
        ox_mention = OX_MARKDOWN_LINK
    return _join_markdown_blocks(
        [build_star_message(reporter_self.master, markdown=True), ox_mention]
    )


def register_user_notification(master, key, template, value=None, extras=None):
    """Register or extend a user-facing notification on a Megalinter instance.

    A notification has a stable ``key`` so multiple callers can contribute to
    the same message. ``template`` is a ``str.format`` string that may
    reference ``{values}`` (joined, backticked list) and any extra
    placeholder defined in ``extras``.
    """
    if not hasattr(master, "user_notifications") or master.user_notifications is None:
        master.user_notifications = {}
    entry = master.user_notifications.setdefault(
        key,
        {"template": template, "values": [], "extras": {}},
    )
    # First registration wins for template / extras so the message stays
    # consistent across contributors. New extras keys are still merged in.
    if not entry.get("template"):
        entry["template"] = template
    if extras:
        for extra_key, extra_value in extras.items():
            entry["extras"].setdefault(extra_key, extra_value)
    if value is not None and value not in entry["values"]:
        entry["values"].append(value)
    return entry


def build_user_notifications(master):
    """Render all registered user notifications as a list of strings."""
    notifications = getattr(master, "user_notifications", None) or {}
    rendered = []
    for entry in notifications.values():
        values = sorted(set(entry.get("values", [])))
        template = entry.get("template", "") or ""
        # Skip entries whose template expects values but has none
        if not values and "{values}" in template:
            continue
        formatted_values = ", ".join(f"`{v}`" for v in values) if values else ""
        try:
            line = template.format(
                values=formatted_values, **(entry.get("extras", {}) or {})
            )
        except (KeyError, IndexError):
            # Fall back to the raw template if a placeholder is missing
            line = template
        rendered.append(line)
    return rendered


def log_link(label, url):
    if url == "":
        return label
    else:
        return f"[{label}]({url})"


def linter_display_name(linter):
    if getattr(linter, "is_plugin", False) is True:
        return f"{linter.linter_name} (plugin)"
    return linter.linter_name


# A plugin of the catalog links to its page in the MegaLinter documentation. Other plugins link
# to the tool of their community author, or to the plugins catalog when their descriptor gives
# no valid URL (SARIF requires a URI)
def get_linter_doc_url(linter):
    if getattr(linter, "is_plugin", False) is True:
        doc_page = getattr(linter, "plugin_doc_page", None)
        if isinstance(doc_page, str) and re.match(r"^[a-z0-9-]+$", doc_page):
            return f"{ML_DOC_URL}/plugins/{doc_page}"
        linter_url = getattr(linter, "linter_url", None)
        if isinstance(linter_url, str) and re.match(
            r"^https?://[^\s()<>\[\]`\"']+$", linter_url
        ):
            return linter_url
        return f"{ML_DOC_URL}/plugins/"
    lang_lower = linter.descriptor_id.lower()
    linter_name_lower = linter.linter_name.lower().replace("-", "_")
    linter_doc_url = f"{ML_DOC_URL_DESCRIPTORS_ROOT}/{lang_lower}_{linter_name_lower}"
    return linter_doc_url


def _ci_sections_enabled(request_id) -> bool:
    return (
        utils.is_ci()
        and config.get(request_id, "CONSOLE_REPORTER_SECTIONS", "true") == "true"
    )


def log_section_start(request_id, section_key: str, section_title: str):
    if _ci_sections_enabled(request_id):
        return ci_providers.get_ci_provider(None).log_section_start(
            section_key, section_title
        )
    return section_title


def log_section_end(request_id, section_key):
    if _ci_sections_enabled(request_id):
        return ci_providers.get_ci_provider(None).log_section_end(section_key)
    return ""


def build_reporter_start_message(reporter, redis_stream=False) -> dict:
    result = {
        "messageType": "megalinterStart",
        "megaLinterStatus": "created",
        "linters": [],
        "requestId": reporter.master.request_id,
    }
    linterResults = []
    for linter in reporter.master.linters:
        if linter.is_active is True:
            linterResults += [get_linter_infos(linter)]
    result["linters"] = linterResults
    return manage_redis_stream(result, redis_stream)


def build_reporter_external_result(reporter, redis_stream=False) -> dict:
    result = {
        "messageType": "megalinterComplete",
        "megaLinterStatus": "completed",
        "requestId": reporter.master.request_id,
    }
    return manage_redis_stream(result, redis_stream)


def build_linter_reporter_start_message(reporter, redis_stream=False) -> dict:
    result = {"messageType": "linterStart", "linterStatus": "started"}
    result = result | get_linter_infos(reporter.master)
    return manage_redis_stream(result, redis_stream)


def build_linter_reporter_external_result(reporter, redis_stream=False) -> dict:
    success_msg = "No errors were found in the linting process"
    error_not_blocking = "Errors were detected but are considered not blocking"
    error_msg = f"Found {reporter.master.total_number_errors} errors"
    status_message = (
        success_msg
        if reporter.master.status == "success" and reporter.master.return_code == 0
        else (
            error_not_blocking
            if reporter.master.status == "error" and reporter.master.return_code == 0
            else error_msg
        )
    )
    result = {
        "messageType": "linterComplete",
        "linterStatus": "success" if reporter.master.return_code == 0 else "error",
        "linterErrorNumber": reporter.master.total_number_errors,
        "linterStatusMessage": status_message,
        "linterElapsedTime": round(reporter.master.elapsed_time_s, 2),
    }
    if len(reporter.master.lint_command_log) > 0:
        result["linterCliCommand"] = reporter.master.lint_command_log
    result = result | get_linter_infos(reporter.master)
    if (
        reporter.master.sarif_output_file is not None
        and os.path.isfile(reporter.master.sarif_output_file)
        and os.path.getsize(reporter.master.sarif_output_file) > 0
    ):
        with open(
            reporter.master.sarif_output_file, "r", encoding="utf-8"
        ) as linter_sarif_file:
            result["outputSarif"] = json.load(linter_sarif_file)
    else:
        text_report_sub_folder = config.get(
            reporter.master.request_id, "TEXT_REPORTER_SUB_FOLDER", "linters_logs"
        )
        text_file_name = (
            f"{reporter.report_folder}{os.path.sep}"
            f"{text_report_sub_folder}{os.path.sep}"
            f"{reporter.master.name}-{reporter.master.status.upper()}.log"
        )
        if os.path.isfile(text_file_name):
            with open(text_file_name, "r", encoding="utf-8") as text_file:
                result["outputText"] = text_file.read()
                json_in_stdout = utils.find_json_in_stdout(result["outputText"], False)
                if json_in_stdout != "":
                    result["outputJson"] = json.loads(json_in_stdout)
        else:
            logging.warning(
                "External Message: Unable to find linter output, "
                "there is a probably an error within MegaLinter Worker"
            )
            result["outputText"] = (
                f"Internal error: unable to find linter output in {text_file_name}"
            )
    return manage_redis_stream(result, redis_stream)


def get_linter_infos(linter):
    linter_doc_url = get_linter_doc_url(linter)
    linter_infos = {
        "descriptorId": linter.descriptor_id,
        "linterId": linter.linter_name,
        "linterKey": linter.name,
        "linterVersion": linter.get_linter_version(),
        "linterCliLintMode": linter.cli_lint_mode,
        "requestId": linter.master.request_id,
        "docUrl": linter_doc_url,
        "isFormatter": linter.is_formatter,
        "isSBOM": linter.is_sbom,
    }
    if linter.cli_lint_mode in ["file", "list_of_files"]:
        linter_infos["filesNumber"] = len(linter.files)
    if linter.linter_icon_png_url is not None:
        linter_infos["iconPngUrl"] = linter.linter_icon_png_url
    return linter_infos


def manage_redis_stream(result, redis_stream):
    # Redis does not accept certain types of values: convert them
    if redis_stream is True:
        for result_key, result_val in result.items():
            if isinstance(result_val, dict):
                result[result_key] = json.dumps(result_val)
            elif isinstance(result_val, bool):
                result[result_key] = int(result_val)
    return result


def build_webhook_headers(request_id: str) -> dict:
    headers = {
        "accept": "application/json",
        "content-type": "application/json",
    }
    if config.exists(request_id, "WEBHOOK_REPORTER_BEARER_TOKEN"):
        headers["authorization"] = (
            f"Bearer {config.get(request_id, 'WEBHOOK_REPORTER_BEARER_TOKEN')}"
        )
    return headers


def post_webhook_message(hook_url: str, payload: object, reporter, success_label: str):
    # Imported on use: loading this library at startup slows down every run
    import requests

    context = ""
    if reporter.scope == "linter":
        context = (
            f" for {reporter.master.descriptor_id}"
            f" with {reporter.master.linter_name}"
        )
    # URL given by the caller of MegaLinter Server
    if (
        config.get(
            reporter.master.request_id, "WEBHOOK_REPORTER_URL_FROM_REQUEST", "false"
        )
        == "true"
    ):
        post_request_webhook_message(hook_url, payload, f"{success_label}{context}")
        return
    try:
        response = requests.post(
            hook_url,
            headers=build_webhook_headers(reporter.master.request_id),
            json=payload,
            timeout=NETWORK_TIMEOUT_SECONDS,
        )
        if 200 <= response.status_code < 299:
            logging.debug(
                f"[WebHook Reporter] Successfully posted {success_label}{context}"
            )
        else:
            logging.warning(
                f"[WebHook Reporter] Error posting {success_label}{context}: {response.status_code}\n"
                f"API response: {response.text}"
            )
    except requests.exceptions.RequestException as e:
        logging.warning(
            f"[WebHook Reporter] Error posting {success_label}{context}: "
            + config.describe_request_error(e)
        )


def post_request_webhook_message(hook_url: str, payload: object, label: str):
    try:
        request_url.post_json(hook_url, payload, NETWORK_TIMEOUT_SECONDS)
        logging.debug(f"[WebHook Reporter] Successfully posted {label}")
    except (
        remote_fetch.RemoteFetchBlocked,
        OSError,
        http.client.HTTPException,
    ) as e:
        logging.warning(f"[WebHook Reporter] Error posting {label}: {e}")


def send_redis_message(reporter_self, message_data):
    # Imported on use: loading this library at startup slows down every run
    from redis import Redis
    from redis.backoff import ExponentialWithJitterBackoff
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.retry import Retry

    try:
        redis = Redis(
            host=reporter_self.redis_host,
            port=reporter_self.redis_port,
            db=0,
            socket_timeout=NETWORK_TIMEOUT_SECONDS,
            # By default, redis also retries the timeouts, up to 10 times
            retry=Retry(
                ExponentialWithJitterBackoff(base=1, cap=10),
                3,
                supported_errors=(RedisConnectionError,),
            ),
        )
        logging.debug("REDIS Connection: " + str(redis.info()))
        if reporter_self.redis_method == "STREAM":
            resp = redis.xadd(reporter_self.stream_key, message_data)
        else:
            resp = redis.publish(reporter_self.pubsub_channel, json.dumps(message_data))
        logging.info("REDIS RESP" + str(resp))
    except ConnectionError as e:
        if reporter_self.scope == "linter":
            logging.warning(
                f"[Redis Linter Reporter] Error posting message for {reporter_self.master.descriptor_id}"
                f" with {reporter_self.master.linter_name}: Connection error {str(e)}"
            )
        else:
            logging.warning(
                f"[Redis Reporter] Error posting message for MegaLinter: Connection error {str(e)}"
            )
    except Exception as e:
        if reporter_self.scope == "linter":
            logging.warning(
                f"[Redis Linter Reporter] Error posting message for {reporter_self.master.descriptor_id}"
                f" with {reporter_self.master.linter_name}: Error {str(e)}"
            )
            logging.warning(
                "[Redis Linter Reporter] Redis Message data: " + str(message_data)
            )
        else:
            logging.warning(
                f"[Redis Reporter] Error posting message for MegaLinter: Error {str(e)}"
            )
            logging.warning("[Redis Reporter] Redis Message data: " + str(message_data))


def _separate_linters_by_issues(linters):
    linters_with_issues = []
    linters_ok = []

    for linter in linters:
        if linter.is_active is True:
            # Check if linter has errors or warnings (fixes alone are not considered issues)
            has_errors = linter.number_errors > 0
            has_warnings = linter.total_number_warnings > 0

            if has_errors or has_warnings:
                linters_with_issues.append(linter)
            else:
                linters_ok.append(linter)

    return linters_with_issues, linters_ok


def _sort_linters_by_icon_severity(linter):
    icon_priority = _ICON_SEVERITY_ORDER[get_linter_status_icon(linter)]
    return (icon_priority, linter.linter_name.lower())


def _build_table_content(linters, reporter_self, action_run_url):
    # Imported on use: loading this library at startup slows down every run
    from pytablewriter import Align, MarkdownTableWriter
    from pytablewriter.style import Style

    table_header = [
        "Descriptor",
        "Linter",
        "Files",
        "Fixed",
        "Errors",
        "Max errors",
        "Warnings",
    ]
    table_column_styles = [
        Style(align=Align.LEFT),
        Style(align=Align.LEFT),
        Style(align=Align.RIGHT),
        Style(align=Align.RIGHT),
        Style(align=Align.RIGHT),
        Style(align=Align.RIGHT),
        Style(align=Align.RIGHT),
    ]
    if reporter_self.master.show_elapsed_time is True:
        table_header += ["Elapsed time"]
        table_column_styles += [Style(align=Align.RIGHT)]

    table_data_raw = []
    for linter in linters:
        if linter.is_active is True:
            linter_data = get_linter_summary_data(linter, action_run_url)

            first_col = f"{linter_data['status']} {linter_data['descriptor_id']}"
            table_line = [
                first_col,
                linter_data["linter_link"],
                linter_data["found"],
                linter_data["nb_fixed_cell"],
                linter_data["errors_cell"],
                linter_data["max_errors_cell"],
                linter_data["warnings_cell"],
            ]
            if reporter_self.master.show_elapsed_time is True:
                table_line += [str(linter_data["elapsed_time"]) + "s"]
            table_data_raw += [table_line]

    # Build markdown table
    writer = MarkdownTableWriter(
        headers=table_header,
        column_styles=table_column_styles,
        value_matrix=table_data_raw,
    )
    return str(writer)


# A linter reporting in SARIF writes nothing to stdout, so its details section
# would otherwise be a dead end ("No output available"). Point at the SARIF
# report to open instead, linked to the artifacts the footer already links to.
# The condition is the linter's SARIF intent, not the presence of the file:
# SarifReporter runs first (processing_order -9999) and deletes the per-linter
# SARIF files when LOG_FILE is "none", so a filesystem check would be flaky
def _build_missing_output_message(linter, action_run_url, default_message):
    if (
        linter.can_output_sarif is not True
        or linter.output_sarif is not True
        or linter.sarif_output_file is None
    ):
        return default_message
    # Mirrors how Linter.get_sarif_arguments() builds the path, so the message
    # stays a clean path inside the report folder even when report_folder is
    # not set (relpath would then walk out with ../..)
    sarif_report = f"sarif/{os.path.basename(linter.sarif_output_file)}"
    message = f"No text output: {linter.linter_name} reports in SARIF format."
    if action_run_url != "":
        return (
            f"{message} Download [MegaLinter artifacts]({action_run_url}) "
            f"and open `{sarif_report}`"
        )
    return f"{message} See `{sarif_report}` in MegaLinter artifacts"


def _build_sections_content(
    linters_with_issues, linters_ok, reporter_self, action_run_url, max_total_chars
):
    content = ""

    # Calculate available space per linter based on total linters with issues
    total_linters_with_issues = len(linters_with_issues)
    max_chars_per_linter = max_total_chars // max(total_linters_with_issues, 1)

    # Build sections for linters with issues first
    for linter in linters_with_issues:
        linter_data = get_linter_summary_data(linter, action_run_url)

        # Build section header summary
        # Build concise single-line summary
        status_icon = linter_data["status"]
        descriptor = linter_data["descriptor_id"]
        linter_name = linter.linter_name

        # Start with basic info
        summary_text = f"{status_icon} {descriptor} / {linter_name}"

        # Add most critical info only (without hyperlinks for sections format)
        if linter.number_errors > 0:
            error_word = "error" if linter.total_number_errors == 1 else "errors"
            summary_text += f" - {linter.total_number_errors} {error_word}"
        elif linter.total_number_warnings > 0:
            warning_word = (
                "warning" if linter.total_number_warnings == 1 else "warnings"
            )
            summary_text += f" - {linter.total_number_warnings} {warning_word}"
        elif linter_data["nb_fixed_cell"] and linter_data["nb_fixed_cell"] != "":
            # For nb_fixed_cell, use the plain value without links
            fixed_count = (
                str(linter.number_fixed)
                if linter.try_fix is True and linter.cli_lint_mode != "project"
                else "yes"
            )
            summary_text += f" - {fixed_count} fixed"

        # Get linter text output for details section
        text_report_sub_folder = config.get(
            reporter_self.master.request_id, "TEXT_REPORTER_SUB_FOLDER", "linters_logs"
        )
        text_file_name = (
            f"{reporter_self.report_folder}{os.path.sep}"
            f"{text_report_sub_folder}{os.path.sep}"
            f"{linter.name}-{linter.status.upper()}.log"
        )

        linter_output = ""
        raw_linter_output = ""
        if os.path.isfile(text_file_name):
            try:
                with open(text_file_name, "r", encoding="utf-8") as text_file:
                    full_output = text_file.read()
                    # Store raw output for AI analysis
                    separator_pos = full_output.find("Linter raw log:")
                    if separator_pos != -1:
                        next_newline = full_output.find("\n", separator_pos)
                        if next_newline != -1:
                            raw_linter_output = full_output[next_newline + 1 :].strip()
                    else:
                        raw_linter_output = full_output

                    # Process output for display
                    linter_output = raw_linter_output
                    # Truncate long output for display
                    if len(linter_output) > max_chars_per_linter:
                        total_chars = len(linter_output)
                        linter_output = (
                            linter_output[-max_chars_per_linter:]
                            + f"\n\n(Truncated to last {max_chars_per_linter} characters out of {total_chars})"
                        )
                    if linter_output.strip():
                        linter_output = build_code_block(linter_output.strip())
                    else:
                        linter_output = _build_missing_output_message(
                            linter, action_run_url, "No output available"
                        )
            except Exception as e:
                linter_output = f"Error reading linter output: {str(e)}"
        else:
            linter_output = _build_missing_output_message(
                linter, action_run_url, "Linter output file not found"
            )

        # Get AI suggestions for this specific linter if available
        ai_suggestion_content = ""
        if linter.llm_suggestion is not None:
            ai_suggestion_content = f"""
🤖 AI-Powered Fix Suggestions for {linter.llm_suggestion['linter']} (by {linter.llm_suggestion['provider']} {linter.llm_suggestion['model']})

{sanitize_untrusted_markdown(linter.llm_suggestion['text'])}

"""

        # Build HTML section with AI suggestions integrated
        LLM_ADVISOR_POSITION = config.get(
            reporter_self.master.request_id,
            "LLM_ADVISOR_POSITION",
            "after_linter_output",
        )
        if LLM_ADVISOR_POSITION == "after_linter_output":
            details_content = linter_output + ai_suggestion_content
        else:
            # If LLM_ADVISOR_POSITION is before_linter_output, put AI suggestions first
            details_content = ai_suggestion_content + linter_output
        if getattr(reporter_self, "markdown_supports_html_details", True):
            content += f"<details>\n<summary>{summary_text}</summary>\n\n{details_content}\n\n</details>\n\n"
        else:
            content += f"### {summary_text}\n\n{details_content}\n\n"

    # Add summary section for OK linters
    if linters_ok:
        content += "### ✅ Linters with no issues\n\n"
        ok_linter_names = []
        for linter in linters_ok:
            linter_data = get_linter_summary_data(linter, action_run_url)

            # Check if this linter has fixes
            has_fixes = linter.try_fix is True and (
                (linter.cli_lint_mode != "project" and linter.number_fixed > 0)
                or (linter.cli_lint_mode == "project" and linter.number_fixed > 0)
            )

            # Build linter name with fix info in parentheses
            linter_text = linter_data["linter_link"]

            if has_fixes:
                if linter.cli_lint_mode == "project":
                    linter_text += " (fixes applied)"
                else:
                    fix_word = "fix" if linter.number_fixed == 1 else "fixes"
                    linter_text += f" ({linter.number_fixed} {fix_word})"

            ok_linter_names.append((linter.linter_name, linter_text))

        # Sort alphabetically by linter name and extract the formatted text
        ok_linter_names.sort(key=lambda x: x[0])
        sorted_linter_texts = [text for _, text in ok_linter_names]

        content += ", ".join(sorted_linter_texts) + "\n\n"

    return content


def build_markdown_summary_sections_table(
    reporter_self, action_run_url="", max_total_chars=40000
):
    blocks = [build_markdown_summary_header(reporter_self, action_run_url)]

    # Separate linters into two groups: those with issues and those that are OK
    linters_with_issues, linters_ok = _separate_linters_by_issues(
        reporter_self.master.linters
    )

    # Sort linters with issues by severity
    linters_with_issues.sort(key=_sort_linters_by_icon_severity)

    # Build sections content for linters with issues only
    if linters_with_issues:
        blocks += [
            "## Linters with Issues",
            _build_sections_content(
                linters_with_issues, [], reporter_self, action_run_url, max_total_chars
            ),
        ]

    # Build table for all linters
    blocks += [
        _build_table_content(
            reporter_self.master.linters, reporter_self, action_run_url
        ),
        build_markdown_summary_footer(reporter_self, action_run_url),
    ]

    p_r_msg = _join_markdown_blocks(blocks)
    logging.debug("\n" + p_r_msg)
    return p_r_msg


def build_markdown_summary_table_sections(
    reporter_self, action_run_url="", max_total_chars=40000
):
    # Build table for all linters first
    blocks = [
        build_markdown_summary_header(reporter_self, action_run_url),
        _build_table_content(
            reporter_self.master.linters, reporter_self, action_run_url
        ),
    ]

    # Separate linters into two groups: those with issues and those that are OK
    linters_with_issues, linters_ok = _separate_linters_by_issues(
        reporter_self.master.linters
    )

    # Sort linters with issues by severity
    linters_with_issues.sort(key=_sort_linters_by_icon_severity)

    # Build sections content for linters with issues only
    if linters_with_issues:
        blocks += [
            "## Detailed Issues",
            _build_sections_content(
                linters_with_issues, [], reporter_self, action_run_url, max_total_chars
            ),
        ]

    blocks.append(build_markdown_summary_footer(reporter_self, action_run_url))

    p_r_msg = _join_markdown_blocks(blocks)
    logging.debug("\n" + p_r_msg)
    return p_r_msg
