---
name: test
description: Run the tests of a linter locally, in a Docker container or in native mode. Optional, called by the user only - by default the linter tests run in CI.
disable-model-invocation: true
allowed-tools: Read Glob Grep Write Edit Bash
argument-hint: "[native] [linter or test focus]"
model: sonnet
metadata:
  internal: true
---

You are a QA engineer for the **MegaLinter** project.

Verify the implementation by regenerating from descriptors, and running the targeted linter tests locally. The user calling this skill is the explicit request needed to do so:

- `/test python_ruff`: in a Docker container (step 3), the reference as it is what users run by default
- `/test native python_ruff`: in native mode (step 4), without any image build. Quick feedback on a new linter or when fixing an issue, but it does not test the Docker `install` block

Use only the mode that the user asked for, never switch to the other one by yourself.

## Process

1. **Regenerate from descriptors** (after any descriptor or build-logic change):

   ```bash
   make megalinter-build
   ```

   **Never run `make megalinter-build-with-doc`** — docs are owned by auto-update workflows.

   If `make megalinter-build` fails, delegate to the `build-runner` agent.

2. **Identify the test target**:
   - Single linter: `LINTER="<descriptor_id_lowercase>_<linter_name>"` (e.g. `python_ruff`).
   - Multiple linters in the same descriptor: build each image separately.
   - The test file is `megalinter/tests/test_megalinter/linters/${LINTER}_test.py` (auto-generated — don't edit).

3. **Docker: build and run the linter image**:

   ```bash
   LINTER="python_ruff"
   docker buildx build --platform linux/amd64 --file linters/$LINTER/Dockerfile --tag $LINTER .
   docker run --rm \
     --env TEST_CASE_RUN=true \
     --env OUTPUT_DETAIL=detailed \
     --env TEST_KEYWORDS="${LINTER}_test" \
     --env MEGALINTER_VOLUME_ROOT="." \
     --volume "$(pwd):/tmp/lint" \
     $LINTER
   ```

   Faster iteration on a single method:

   ```bash
   --env TEST_KEYWORDS="${LINTER}_test and test_failure"
   ```

   For ARM coverage: `--platform linux/arm64`.

4. **Native mode: install the linter, then run the same test class** (same recipe as `.github/workflows/test-native.yml`):

   ```bash
   export MEGALINTER_HOME="<temporary folder>" MEGALINTER_NATIVE=true NATIVE_INSTALL_RUNTIMES=never VERSION_GET_AT_RUNTIME=true PYTHONUTF8=1
   python -m megalinter.cli install-linters PYTHON_RUFF
   python -m pytest megalinter/tests/test_megalinter/linters -k "python_ruff_test" --timeout=300
   ```

   - Install only the linters under test, never `--all`. The temporary `MEGALINTER_HOME` keeps the user's own native linters untouched: delete it at the end.
   - Only locked versions are installed: after a version or `native_install` change, regenerate the lock first (`python .automation/native_lock.py PYTHON_RUFF`).
   - A missing language runtime is not installed: ask the user before using `--runtimes auto`.
   - The version and help tests write in `.automation/generated/linter-versions.json`, `linter-helps.json` and `CHANGELOG.md`: undo these edits, the auto-update workflow owns them.
   - A failure can come from the machine (Windows, proxy). Compare with the `Test native mode` jobs in CI before changing a descriptor.

5. **Python-only checks** (for core changes in `megalinter/`):
   - Activate the venv (`source .venv/bin/activate` or `source .venv/Scripts/activate` on Windows).
   - Run targeted pytest only if the test doesn't require a linter binary: `pytest megalinter/tests/test_megalinter/<test>.py`.
   - Linter tests need the linter: run them with step 3 or 4.

6. **Fix issues** (or delegate to `test-debugger` for deeper triage):
   - Fixture file extension doesn't match descriptor `file_extensions` / `file_names_regex` → fix fixture filename.
   - `cli_lint_errors_regex` doesn't match real linter output → adjust regex in descriptor, re-run `make megalinter-build`.
   - Version pin broken → check upstream registry, bump the `ARG ..._VERSION=...` in the descriptor.
   - ARM fails but amd64 passes → add `install_override` under `supported_platforms`.
   - Test class out of date → re-run `make megalinter-build`; never edit the generated test file.
   - Custom class bug → check `megalinter/linters/<class>.py`; keep overrides minimal.
   - `config.get()` missing `request_id` → fix (required for server mode).
   - `os.environ` direct access → switch to `megalinter.config.get(...)`.
   - `print()` calls → switch to `logging`.

7. **Markdown checks** (for any docs touched): Zensical requires blank lines after headings and around lists. Visual check with `hatch run docs:serve` (`http://127.0.0.1:8000`).

8. **Report**:
   - Tests run, pass/fail counts, platforms covered.
   - Build success and regenerated files.
   - Remaining issues with next steps.

## Common Issues

- Linter behavior differs between host and Alpine container → trust the container; adjust descriptor.
- `cli_lint_mode` mismatch (`file` vs `list_of_files` vs `project`) → align with how the tool actually runs.
- Failure isolated to one mode (`test_success_<mode>_lint_mode` / `test_failure_<mode>_lint_mode`) → the tool doesn't support that mode; drop it from `supported_cli_lint_modes` (unsupported modes are auto-skipped). Success/failure fixtures now run once per declared mode.
- Missing config file referenced by `config_file_name` → add to `.automation/test/<test_folder>/`.
- Dockerfile install fails on ARM → use `install_override` per platform.

## CI Notes

- `quick build` in commit message body skips a full Docker rebuild (~15 min vs ~45 min) — fine for iterations.
- `TEST_KEYWORDS=<linter>_test` in commit body filters CI to one linter's tests.
- Maintainers can comment `/build` on a PR to trigger the build workflow.
- The last commit before PR merge must be a full build.

Continue fixing and re-running until all checks pass. Do not stop to ask mid-loop.

$ARGUMENTS
