import json
import logging
import os
import random
import re
from json.decoder import JSONDecodeError
from os import fdopen
from shutil import move
from tempfile import mkstemp

from megalinter import config, logger
from megalinter.utils_reporter import get_linter_doc_url

HUMAN_STYLES = ["compact", "snippet"]
HUMAN_LEVELS = {"error": "error", "warning": "warning", "note": "note", "none": "info"}
HUMAN_NO_MESSAGE = "(no message)"
HUMAN_SNIPPET_MAX_LINE_LENGTH = 240
HUMAN_SNIPPET_MAX_FILE_BYTES = 5_000_000


def normalize_sarif_files(linter):
    if (
        linter.sarif_output_file is not None
        and os.path.isfile(linter.sarif_output_file)
        and os.path.getsize(linter.sarif_output_file) > 0
    ):
        # Read SARIF output file

        load_ok = False
        # utf-8-sig: some linters (ex: roslynator, on .NET) write a BOM
        with open(
            linter.sarif_output_file, "r", encoding="utf-8-sig"
        ) as linter_sarif_file:
            # parse sarif file
            try:
                linter_sarif_obj = json.load(linter_sarif_file)
                load_ok = True
            except JSONDecodeError as e:
                # JSON decoding error
                logging.error(
                    f"[SARIF reporter] ERROR: Unable to decode {linter.name} "
                    f"SARIF file {linter.sarif_output_file}"
                )
                logging.error(str(e))
                logging.debug(f"SARIF File content:\n{linter_sarif_file.read()}")
            except Exception as e:  # noqa: E722
                # Other error
                logging.error(
                    f"[SARIF reporter] ERROR: Unknown error with {linter.name} "
                    f"SARIF file {linter.sarif_output_file}"
                )
                logging.error(str(e))
        if load_ok is True:
            linter_sarif_obj = fix_sarif(linter_sarif_obj, linter)

            result_json = json.dumps(linter_sarif_obj, sort_keys=True, indent=2)

            with open(linter.sarif_output_file, "w", encoding="utf-8") as sarif_file:
                sarif_file.write(result_json)
                logging.info(
                    f"[SARIF Reporter] Generated {linter.name} report: {linter.sarif_output_file}"
                )

            # In case SARIF is active, and default workspace is set, clear that from sarif files
            default_workspace = config.get(linter.request_id, "DEFAULT_WORKSPACE")
            if (
                config.get(
                    linter.request_id, "SARIF_REPORTER_NORMALIZE_LINTERS_OUTPUT", True
                )
                == "true"
                and default_workspace
            ):
                clear_default_workspace_prefix(
                    linter.sarif_output_file, default_workspace
                )


# Add the runs of the source SARIF log to the target one. The rules of a run are
# merged by id, and the rule indexes of the added results follow
def merge_sarif_logs(target: dict, source: dict):
    target_runs = target.setdefault("runs", [])
    for run_index, source_run in enumerate(source.get("runs", [])):
        if run_index >= len(target_runs):
            target_runs.append(source_run)
            continue
        target_run = target_runs[run_index]
        rules = (
            target_run.setdefault("tool", {})
            .setdefault("driver", {})
            .setdefault("rules", [])
        )
        rule_indexes = {rule.get("id"): index for index, rule in enumerate(rules)}
        index_map = {}
        source_rules = source_run.get("tool", {}).get("driver", {}).get("rules", [])
        for source_index, rule in enumerate(source_rules):
            if rule.get("id") not in rule_indexes:
                rule_indexes[rule.get("id")] = len(rules)
                rules.append(rule)
            index_map[source_index] = rule_indexes[rule.get("id")]
        results = target_run.setdefault("results", [])
        for result in source_run.get("results", []):
            if "ruleIndex" in result:
                result["ruleIndex"] = index_map.get(
                    result["ruleIndex"], result["ruleIndex"]
                )
            results.append(result)
        if "artifacts" in source_run:
            target_run["artifacts"] = (
                target_run.get("artifacts", []) + source_run["artifacts"]
            )


# GitHub code scanning accepts at most 25 runs in one upload: the combined report holds
# one run, "MegaLinter", whose rule ids are prefixed with the linter key
def merge_linter_runs(runs_by_linter: list, driver: dict) -> dict:
    rules: list = []
    results: list = []
    invocations: list = []
    uri_base_ids: dict = {}
    linters: list = []
    for linter_key, run in runs_by_linter:
        linter_driver = run.get("tool", {}).get("driver", {})
        linters.append(
            {
                key: value
                for key, value in {
                    "key": linter_key,
                    "name": linter_driver.get("name"),
                    "version": linter_driver.get("version")
                    or linter_driver.get("semanticVersion"),
                    "informationUri": linter_driver.get("informationUri"),
                }.items()
                if value
            }
        )
        rule_offset = len(rules)
        linter_rules = linter_driver.get("rules", [])
        for rule in linter_rules:
            rules.append({**rule, "id": f"{linter_key}/{rule.get('id', '')}"})
        artifacts = run.get("artifacts", [])
        for result in run.get("results", []):
            result = dict(result)
            rule_index = result.pop("ruleIndex", None)
            rule_ref = result.pop("rule", None) or {}
            rule_id = result.get("ruleId") or rule_ref.get("id")
            if (
                rule_id is None
                and isinstance(rule_index, int)
                and rule_index < len(linter_rules)
            ):
                rule_id = linter_rules[rule_index].get("id")
            result["ruleId"] = f"{linter_key}/{rule_id}" if rule_id else linter_key
            if (
                isinstance(rule_index, int)
                and rule_index < len(linter_rules)
                and "toolComponent" not in rule_ref
            ):
                result["ruleIndex"] = rule_offset + rule_index
            for location in result.get("locations", []) + result.get(
                "relatedLocations", []
            ):
                _resolve_artifact_index(location, artifacts)
            results.append(result)
        invocations += run.get("invocations", [])
        uri_base_ids.update(run.get("originalUriBaseIds", {}))
    merged: dict = {
        "tool": {"driver": {**driver, "rules": rules}},
        "results": results,
        "properties": {"megalinterLinters": linters},
    }
    if len(invocations) > 0:
        merged["invocations"] = invocations
    if len(uri_base_ids) > 0:
        merged["originalUriBaseIds"] = uri_base_ids
    return merged


# Results of the merged run can not point at the artifacts of their own run: write the uri
def _resolve_artifact_index(location: dict, artifacts: list):
    artifact_location = location.get("physicalLocation", {}).get("artifactLocation")
    if artifact_location is None or "index" not in artifact_location:
        return
    index = artifact_location.pop("index")
    if "uri" not in artifact_location and isinstance(index, int):
        if index < len(artifacts):
            artifact_location.update(artifacts[index].get("location", {}))


def clear_default_workspace_prefix(file_path, default_workspace):
    # The workspace is matched literally. On Windows (native mode) it can appear
    # with forward slashes (URIs) or with JSON-escaped backslashes
    workspace_patterns = []
    for variant, separator in (
        (default_workspace, "/"),
        (default_workspace.replace("\\", "/"), "/"),
        (default_workspace.replace("\\", "\\\\"), "\\\\"),
    ):
        pattern = re.escape(variant) + re.escape(separator)
        if pattern not in workspace_patterns:
            workspace_patterns.append(pattern)
    patterns = []
    for workspace_pattern in workspace_patterns:
        patterns += [
            r'(?P<def_ws_context>\s+"uri"\:\s")' + workspace_pattern,
            r'(?P<def_ws_context>\s+"uri"\:\s"file://)' + workspace_pattern,
            r'(?P<def_ws_context>\s+")' + workspace_pattern,
        ]

    # Create temp file
    fh, abs_path = mkstemp()
    with fdopen(fh, "w") as new_file:
        with open(file_path) as old_file:
            for line in old_file:
                new_line = line
                matched = False
                for p in patterns:
                    match = re.match(p, line)

                    if match:
                        matched = True
                        replaced = re.sub(p, match.group("def_ws_context"), line)
                        new_file.write(replaced)

                if not matched:
                    new_file.write(new_line)
    move(abs_path, file_path)


# Some SARIF linter output contain errors (like references to line 0)
# We must correct them so SARIF is valid
def fix_sarif(linter_sarif_obj, linter):
    # browse runs
    if "runs" in linter_sarif_obj:
        for id_run, run in enumerate(linter_sarif_obj["runs"]):
            # Add MegaLinter info
            run_properties = run["properties"] if "properties" in run else {}
            run_properties["megalinter"] = {
                "linterKey": linter.name,
                "docUrl": get_linter_doc_url(linter),
                "linterVersion": linter.get_linter_version(),
            }
            if getattr(linter, "is_plugin", False) is True:
                run_properties["megalinter"]["plugin"] = True
            run["properties"] = run_properties

            # Update linter name in case there are duplicates
            if (
                "tool" in run
                and "driver" in run["tool"]
                and "name" in run["tool"]["driver"]
                and linter.master.megalinter_flavor
                != "none"  # single linter image case
            ):
                run["tool"]["driver"]["name"] = (
                    run["tool"]["driver"]["name"] + " (MegaLinter " + linter.name + ")"
                )

            # fix missing informationUri
            if (
                "tool" in run
                and "driver" in run["tool"]
                and "informationUri" not in run["tool"]["driver"]
            ):
                run["tool"]["driver"]["informationUri"] = get_linter_doc_url(linter)

            # fix missing version
            if (
                "tool" in run
                and "driver" in run["tool"]
                and "version" not in run["tool"]["driver"]
            ):
                run["tool"]["driver"]["version"] = linter.get_linter_version()

            # fix duplicate rules property
            if (
                "tool" in run
                and "driver" in run["tool"]
                and "rules" in run["tool"]["driver"]
            ):
                rules = run["tool"]["driver"]["rules"]
                rules_updated: list = []
                for rule in rules:
                    # If duplicate id, update duplicate items ids with a random value
                    if "id" in rule and any(
                        "id" in rule_item and rule_item["id"] == rule["id"]
                        for rule_item in rules_updated
                    ):
                        rule["id"] = (
                            rule["id"] + "_DUPLICATE_" + str(random.randint(1, 99999))
                        )
                    rules_updated += [rule]
                run["tool"]["driver"]["rules"] = rules_updated

            # fix results property
            if "results" in run:
                # browse run results
                for id_result, result in enumerate(run["results"]):
                    if "fixes" in result:
                        result["fixes"] = [
                            fix for fix in result["fixes"] if fix.get("artifactChanges")
                        ]
                        if not result["fixes"]:
                            del result["fixes"]
                    if "locations" in result:
                        # browse result locations
                        for id_location, location in enumerate(result["locations"]):
                            if "physicalLocation" in location:
                                location["physicalLocation"] = (
                                    fix_sarif_physical_location(
                                        location["physicalLocation"]
                                    )
                                )
                            result["locations"][id_location] = location

                    run["results"][id_result] = result
            else:
                # make sure that there is a results entry so GitHub's SARIF validator doesn't cry
                run["results"] = []
            add_missing_result_locations(run, linter)

            # Update run in full list
            linter_sarif_obj["runs"][id_run] = run
    return linter_sarif_obj


# GitHub code scanning rejects a whole SARIF upload as soon as one result has no
# location. A result without one (ex: a failed run reported as a whole) is located at
# line 1 of the linter configuration, else of the MegaLinter configuration, else of
# the first analyzed file: the failure message stays visible. Without any of them,
# the result is dropped
def add_missing_result_locations(run: dict, linter):
    results = run.get("results") or []
    if all(_has_physical_location(result) for result in results):
        return
    uri = _fallback_result_uri(linter)
    kept_results = []
    for result in results:
        if not _has_physical_location(result):
            if uri is None:
                continue
            result["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": uri},
                        "region": {"startLine": 1},
                    }
                }
            ] + (result.get("locations") or [])
        kept_results.append(result)
    if len(kept_results) < len(results):
        logging.warning(
            f"[SARIF] {len(results) - len(kept_results)} result(s) of {linter.name} "
            "removed from the SARIF report: they have no location, and no file of the "
            "workspace can hold them"
        )
    run["results"] = kept_results


def _has_physical_location(result: dict) -> bool:
    return any(
        (location.get("physicalLocation") or {}).get("artifactLocation")
        for location in result.get("locations") or []
    )


def _fallback_result_uri(linter):
    megalinter_config_file = config.get(linter.request_id, "MEGALINTER_CONFIG") or next(
        (
            candidate
            for candidate in config.CONFIG_FILE_CANDIDATES
            if os.path.isfile(os.path.join(linter.workspace, candidate))
        ),
        None,
    )
    for path in [linter.config_file, megalinter_config_file, *(linter.files or [])[:1]]:
        uri = _workspace_file_uri(path, linter.workspace)
        if uri is not None:
            return uri
    return None


# Workspace-relative URI of a file of the workspace (path absolute or relative to the
# workspace), with forward slashes, or None when it is not a file of the workspace
def _workspace_file_uri(path, workspace):
    if not path:
        return None
    workspace_prefix = os.path.join(os.path.abspath(workspace), "")
    absolute_path = os.path.abspath(os.path.join(workspace_prefix, path))
    if not os.path.isfile(absolute_path) or not os.path.normcase(
        absolute_path
    ).startswith(os.path.normcase(workspace_prefix)):
        return None
    return os.path.relpath(absolute_path, workspace_prefix).replace("\\", "/")


# A result is suppressed (ex: # nosemgrep) when all its suppressions are accepted:
# it must be excluded from counts and human-readable details (SARIF 2.1.0 §3.27.23)
# A suppression without status is accepted, "underReview" and "rejected" are not (§3.35.3)
def is_suppressed(result: dict) -> bool:
    suppressions = result.get("suppressions") or []
    return len(suppressions) > 0 and all(
        suppression.get("status", "accepted") == "accepted"
        for suppression in suppressions
    )


# Replace startLine and endLine in region or contextRegion
def fix_sarif_physical_location(physical_location):
    for location_key in physical_location.keys():
        location_item = physical_location[location_key]
        if "startLine" in location_item and location_item["startLine"] == 0:
            location_item["startLine"] = 1
        if "endLine" in location_item and location_item["endLine"] == 0:
            location_item["endLine"] = 1
        if "startColumn" in location_item and location_item["startColumn"] == 0:
            location_item["startColumn"] = 1
        if "endColumn" in location_item and location_item["endColumn"] == 0:
            location_item["endColumn"] = 1
        physical_location[location_key] = location_item
    return physical_location


# Findings of a SARIF file (after normalization), as flat records for the JSON report
def extract_findings(sarif_file, workspace=None):
    if sarif_file is None or not os.path.isfile(sarif_file):
        return None
    with open(sarif_file, "r", encoding="utf-8-sig") as file:
        try:
            sarif_obj = json.load(file)
        except JSONDecodeError:
            return None
    findings = []
    for run in sarif_obj.get("runs") or []:
        for result in run.get("results") or []:
            if is_suppressed(result):
                continue
            findings.append(build_finding(result, workspace))
    return findings


def build_finding(result: dict, workspace=None) -> dict:
    finding = {"level": result.get("level") or "warning"}
    rule_id = result.get("ruleId") or (result.get("rule") or {}).get("id")
    if rule_id:
        finding["rule"] = rule_id
    message = result.get("message") or {}
    text = message.get("text") or message.get("markdown")
    if text:
        finding["message"] = text
    locations = result.get("locations") or []
    physical = (locations[0].get("physicalLocation") or {}) if locations else {}
    uri = (physical.get("artifactLocation") or {}).get("uri")
    if uri:
        finding["file"] = relative_finding_path(uri, workspace)
    region = physical.get("region") or {}
    for sarif_key, key in (
        ("startLine", "line"),
        ("startColumn", "column"),
        ("endLine", "end_line"),
    ):
        if sarif_key in region:
            finding[key] = region[sarif_key]
    return finding


def relative_finding_path(uri: str, workspace=None) -> str:
    path = uri.removeprefix("file://").replace("\\", "/")
    if workspace:
        prefix = workspace.replace("\\", "/").rstrip("/") + "/"
        # file:///C:/... on Windows leaves a leading slash before the drive
        for candidate in (path, path.removeprefix("/")):
            if candidate.startswith(prefix):
                return candidate.removeprefix(prefix)
    return path


def convert_sarif_to_human(sarif_text, request_id, workspace=None) -> str:
    style = config.get(request_id, "SARIF_TO_HUMAN_STYLE", "compact")
    if style not in HUMAN_STYLES:
        logging.warning(
            f"Unknown SARIF_TO_HUMAN_STYLE '{style}' (allowed: "
            f"{', '.join(HUMAN_STYLES)}): using 'compact'"
        )
        style = "compact"
    try:
        sarif_obj = json.loads(sarif_text)
    except JSONDecodeError:
        sarif_obj = None
    if not isinstance(sarif_obj, dict):
        logging.warning("SARIF is not valid JSON: using its raw content as output")
        return sarif_text
    try:
        human_text = format_sarif_for_humans(sarif_obj, style, workspace)
    except (AttributeError, TypeError, ValueError, KeyError, IndexError) as e:
        # A SARIF file is written by a linter: an unexpected structure must not
        # stop the run, its raw content stays readable
        logging.warning(
            f"Unable to read the findings of the SARIF ({e}): using its raw content as output"
        )
        return sarif_text
    # An empty output is normal: the linter found nothing to report
    return logger.sanitize_string(human_text) if human_text else ""


def format_sarif_for_humans(sarif_obj: dict, style: str, workspace=None) -> str:
    lines_cache: dict[str, list | None] = {}
    blocks: list[str] = []
    for run in sarif_obj.get("runs") or []:
        rules = ((run.get("tool") or {}).get("driver") or {}).get("rules") or []
        rules_by_id = {rule.get("id"): rule for rule in rules}
        for result in run.get("results") or []:
            if is_suppressed(result):
                continue
            finding = build_human_finding(result, rules_by_id, workspace)
            if style == "snippet":
                blocks.append(format_snippet_finding(finding, workspace, lines_cache))
            else:
                blocks.append(format_compact_finding(finding))
    return ("\n\n" if style == "snippet" else "\n").join(blocks)


def build_human_finding(result: dict, rules_by_id: dict, workspace=None) -> dict:
    rule_id = result.get("ruleId") or (result.get("rule") or {}).get("id")
    locations = result.get("locations") or []
    physical = (locations[0].get("physicalLocation") or {}) if locations else {}
    uri = (physical.get("artifactLocation") or {}).get("uri")
    region = physical.get("region") or {}
    return {
        "level": HUMAN_LEVELS.get(result.get("level") or "warning", "warning"),
        "rule": rule_id,
        "message": build_human_message(result, rules_by_id.get(rule_id)),
        "file": relative_finding_path(uri, workspace) if uri else None,
        "line": region.get("startLine"),
        "column": region.get("startColumn"),
        "end_line": region.get("endLine"),
        "end_column": region.get("endColumn"),
        "snippet": (region.get("snippet") or {}).get("text"),
    }


def build_human_message(result: dict, rule: dict | None) -> str:
    message = result.get("message") or {}
    text = message.get("text") or message.get("markdown")
    if text:
        for index, argument in enumerate(message.get("arguments") or []):
            text = text.replace("{" + str(index) + "}", str(argument))
    elif rule:
        text = (rule.get("shortDescription") or {}).get("text") or (
            rule.get("fullDescription") or {}
        ).get("text")
    return text.strip() if text and text.strip() else HUMAN_NO_MESSAGE


def human_location(finding: dict) -> str:
    location = finding["file"] or ""
    if location and finding["line"]:
        location += f":{finding['line']}"
        if finding["column"]:
            location += f":{finding['column']}"
    return location


def format_compact_finding(finding: dict) -> str:
    location = human_location(finding)
    prefix = f"{location}: " if location else ""
    rule = f" [{finding['rule']}]" if finding["rule"] else ""
    message = finding["message"].replace("\n", "\n    ")
    return f"{prefix}{finding['level']}: {message}{rule}"


def format_snippet_finding(finding: dict, workspace, lines_cache: dict) -> str:
    rule = f"[{finding['rule']}]" if finding["rule"] else ""
    lines = [f"{finding['level']}{rule}: {finding['message']}"]
    location = human_location(finding)
    if location == "":
        return lines[0]
    source = find_source_line(finding, workspace, lines_cache)
    if source is None:
        lines.append(f"--> {location}")
        return "\n".join(lines)
    gutter = " " * len(str(finding["line"]))
    if len(source) > HUMAN_SNIPPET_MAX_LINE_LENGTH:
        source = source[:HUMAN_SNIPPET_MAX_LINE_LENGTH] + "..."
    start, end = find_caret_span(finding, source)
    # Tabs are kept in front of the carets so they stay aligned with the source line
    indent = "".join("\t" if char == "\t" else " " for char in source[:start])
    lines += [
        f"{gutter}--> {location}",
        f"{gutter} |",
        f"{finding['line']} | {source}",
        f"{gutter} | {indent}{'^' * max(end - start, 1)}",
    ]
    return "\n".join(lines)


def find_caret_span(finding: dict, source: str) -> tuple:
    if not finding["column"]:
        return len(source) - len(source.lstrip()), len(source.rstrip())
    start = min(finding["column"] - 1, len(source))
    end_column = finding["end_column"]
    one_line = finding["end_line"] in [None, finding["line"]]
    if end_column and one_line and end_column > finding["column"]:
        return start, min(end_column - 1, len(source))
    return start, len(source.rstrip())


def find_source_line(finding: dict, workspace, lines_cache: dict) -> str | None:
    line = finding["line"]
    if finding["file"] and isinstance(line, int) and line > 0:
        if finding["file"] not in lines_cache:
            # Only the file of the previous finding is kept: the findings of a file
            # usually follow each other, and keeping every file would hold them all
            # in memory
            lines_cache.clear()
            lines_cache[finding["file"]] = read_workspace_lines(
                finding["file"], workspace
            )
        source_lines = lines_cache[finding["file"]]
        if source_lines is not None and line <= len(source_lines):
            return source_lines[line - 1].rstrip("\r")
    # The linter may have embedded the line in its result
    snippet = finding["snippet"]
    return snippet.splitlines()[0] if snippet else None


# Never read outside the workspace: a path coming from a SARIF file is not trusted
def read_workspace_lines(file: str, workspace) -> list | None:
    root = os.path.realpath(workspace or ".")
    path = os.path.realpath(os.path.join(root, file))
    if (
        not path.startswith(root.rstrip(os.sep) + os.sep)
        or not os.path.isfile(path)
        or os.path.getsize(path) > HUMAN_SNIPPET_MAX_FILE_BYTES
    ):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as source_file:
            return source_file.read().split("\n")
    except OSError:
        return None
