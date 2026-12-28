# Fix REPOSITORY_BETTERLEAKS errors

<!-- generated-descriptor-info-start -->
- Linter: **betterleaks** (MegaLinter key: `REPOSITORY_BETTERLEAKS`)
- Descriptor: **REPOSITORY** (other)
- MegaLinter documentation: <https://megalinter.io/beta/descriptors/repository_betterleaks/>
- Official documentation: <https://github.com/betterleaks/betterleaks>
- Auto-fix support: no (errors must be fixed manually)
- Configuration file: `.betterleaks.toml` (custom path can be defined with `REPOSITORY_BETTERLEAKS_CONFIG_FILE`)
- Ignore file: `.betterleaksignore`
- Rules configuration: <https://github.com/betterleaks/betterleaks/blob/main/docs/config.md>
- How to disable rules inline: <https://github.com/betterleaks/betterleaks/blob/main/docs/scanning.md#allow-signatures>
- How to ignore files and directories: <https://github.com/betterleaks/betterleaks/blob/main/docs/scanning.md#ignore-exact-secret-values>
- Error line format (regex): `leaks found: ([0-9]+)`
- MegaLinter tuning variables (in `.mega-linter.yml`):
  - `DISABLE_LINTERS`: add `REPOSITORY_BETTERLEAKS` to fully disable this linter
  - `REPOSITORY_BETTERLEAKS_DISABLE_ERRORS: true`: keep the linter active but non-blocking
  - `REPOSITORY_BETTERLEAKS_DISABLE_ERRORS_IF_LESS_THAN: <number>`: block only when the error count reaches the threshold — useful on a first install to accept the existing technical debt while preventing it from growing
  - `REPOSITORY_BETTERLEAKS_FILTER_REGEX_EXCLUDE`: **whole folders only**, written with a final `/` (ex: `(web/dist/|web/vendor/)`). betterleaks runs in `project` mode, where a regex matching files is ignored: exclude files with the options of betterleaks itself (`.betterleaks.toml` or `.betterleaksignore`). `ADDITIONAL_EXCLUDED_DIRECTORIES` excludes folder names from every linter
  - `REPOSITORY_BETTERLEAKS_ARGUMENTS`: additional CLI arguments for the linter
- Known non-lint failure patterns (configuration/environment issues, see resolutions in the MegaLinter documentation page):
  - `REPOSITORY_BETTERLEAKS_ERROR_V1_CONFIG`
  - `REPOSITORY_BETTERLEAKS_ERROR_V1_ARGUMENT`
  - `REPOSITORY_BETTERLEAKS_ERROR_V1_IGNORE_FILE`
<!-- generated-descriptor-info-end -->

## Fix instructions

betterleaks scans repository files and git history for hardcoded secrets (API keys, tokens,
credentials) using regex rules, keyword prefilters and Expr-based filters. There is no auto-fix:
every finding must be remediated manually.

For each reported leak:

1. Treat the secret as compromised: revoke or rotate it in the issuing service.
2. Remove it from the code and load it at runtime instead (environment variable, CI secret store, vault).
3. Deleting the line is not enough if the secret was ever committed — it stays in git history. Rotate it regardless, then ignore the historical finding by fingerprint if betterleaks reports it (see below).
4. For fake placeholder values in tests or docs, use an inline allow comment or a fingerprint entry rather than weakening detection rules.

Never add `-v`, `--validate` or `--analyze` to the arguments without the user's agreement: they send the
secrets found to their providers.

If the output contains `unknown configuration fields`, the configuration was written for betterleaks v1 or
gitleaks: convert it with the
[migration guide](https://megalinter.io/latest/descriptors/repository_betterleaks/#migration-from-betterleaks-v1-or-gitleaks).

## Inline disable

Append a `betterleaks:allow` comment on the flagged line (`gitleaks:allow` is also accepted for
backwards compatibility):

```yaml
api_key: 'example-key-for-documentation' # betterleaks:allow
```

## Ignore via configuration

In the ignore file, list one fingerprint per line. It is the SHA-256 of the exact secret value, which is
then ignored in all files and commits. Generate it without trailing newline:

```bash
printf '%s' "$SECRET" | betterleaks fingerprint
```

In the configuration file, skip files globally with a `prefilter` Expr expression, or discard
matches of a single rule with a rule-level `filter`:

```toml
prefilter = '''
matchesAny(attributes["path"], [
  `(?:^|/)node_modules(?:/.*)?$`
])
'''

[[rules]]
id = "github-fine-grained-pat"
description = "GitHub Fine-Grained Personal Access Token"
regex = '''github_pat_\w{82}'''
keywords = ["github_pat_"]
filter = '''finding["secret"] contains "TESTING"'''

[extend]
useDefault = true
```

A rule with the id of a default rule replaces it completely: copy its other properties, like its default
`filter`. `.gitleaks.toml` files are not read.

## With MegaLinter v10

MegaLinter v10 embeds betterleaks v1. The log shows its version. Until the repository is upgraded:

- Do **not** convert the configuration: betterleaks v1 reads its own format, and a `.gitleaks.toml` when there is no `.betterleaks.toml`
- There is no `betterleaks fingerprint` command. In `.betterleaksignore`, list the fingerprints exactly as printed in the scan output: `commit:file:rule-id:start-line` for git scans, `file:rule-id:start-line` for directory scans
- In a `prefilter`, write `filter.matchesAny(get(attributes, "path", ""), [...])` instead of `matchesAny(attributes["path"], [...])`

## When disabling is legitimate

- Clearly fake example credentials in documentation or test fixtures — prefer an inline `betterleaks:allow` comment.
- Secrets already revoked or rotated that persist in git history — ignore the exact fingerprint instead of rewriting published history.
- Generated files or vendored dependencies triggering high-entropy false positives — exclude their paths with a `prefilter` expression.
- Never ignore a live secret: rotate it first. Disabling the linter at MegaLinter level is the last resort.
