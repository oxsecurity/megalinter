#!/usr/bin/env python3
"""
Every active linter must be able to count its errors (only a disabled linter is exempt).
The counting properties are read from the descriptors, so they are tested as shipped,
on extracts of real outputs of the linters
"""

import json
import os
import re
import unittest
from unittest import mock

from megalinter import Linter, config, linter_factory
from megalinter.tests.test_megalinter import sarif_schema

WORKSPACE = os.path.abspath("lint-workspace")
SARIF_LEVELS = ["error", "warning", "note"]
FMT_DIFF = """\
--- old/{0}
+++ new/{0}
@@ -1,2 +1,2 @@
-  ami    = "a"
+  ami = "a"
"""

# Linter key: (number of errors, number of warnings, output of a failed linter)
FAILED_OUTPUTS = {
    # The ignored and suppressed findings are in the total, not in the numbers by severity
    "ACTION_ZIZMOR": (
        4,
        0,
        """\
error[template-injection]: code injection via template expansion
  --> .github/workflows/release-notes.yml:21:32
   |
   = note: audit confidence → High

15 findings (1 ignored, 10 suppressed, 2 unsafe fixes): 0 informational, 0 low, 2 medium, 2 high
""",
    ),
    "API_SPECTRAL": (
        4,
        0,
        """
/tmp/lint/api/api_bad_1.yml
 1:1  warning  info-contact      Info object must have "contact" object.
 1:1    error  oas3-schema       must have required property "info".

✖ 10 problems (4 errors, 6 warnings, 0 infos, 0 hints)
""",
    ),
    "ARM_ARM_TTK": (
        3,
        0,
        """\
Validating arm/arm_bad_1.json
  JSONFiles Should Be Valid
    [+] JSONFiles Should Be Valid (23 ms)
Pass  : 1
Total : 1
Fail  : 0

  Resources Should Have Location
    [-] Resources Should Have Location (5 ms)
        Resource vm Location must be an expression or 'global'
Pass  : 28
Total : 31
Fail  : 3
""",
    ),
    "BASH_EXEC": (
        1,
        0,
        "Error: File:[docker/entrypoints/run-server.sh] is not executable\n",
    ),
    "BASH_SHFMT": (
        2,
        0,
        """\
--- a.sh.orig
+++ a.sh
@@ -1,2 +1,2 @@
-if [ 1 ];then
+if [ 1 ]; then
--- b.sh.orig
+++ b.sh
@@ -1,2 +1,2 @@
-if [ 1 ];then
+if [ 1 ]; then
""",
    ),
    "CLOUDFORMATION_CFN_LINT": (
        3,
        0,
        """\
E3006 Resource type 'AWS::Route53::Unknown' does not exist in 'us-east-1'
cloudformation/bad/cloudformation_bad_1.json:6:10

W2001 Parameter Unused not used.
cloudformation/bad/cloudformation_bad_2.yaml:5:5

E3002 Additional properties are not allowed ('Ttl' was unexpected)
cloudformation/bad/cloudformation_bad_3.json:11:13
""",
    ),
    "COPYPASTE_JSCPD": (12, 0, "Found 12 clones.\n"),
    "CSHARP_CSHARPIER": (
        2,
        0,
        """\
Error ./csharp/bad/csharp_project.csproj - Was not formatted.
  ----------------------------- Expected: Around Line 2 -----------------------------
  <Project Sdk="Microsoft.NET.Sdk">
  ----------------------------- Actual: Around Line 2 -----------------------------
Error ./repository_semgrep/bad/Test.cs - Was not formatted.
  The file did not end with a single newline.
Checked 27 files in 292ms.
""",
    ),
    "CSHARP_DOTNET_FORMAT": (
        2,
        0,
        """\
/tmp/lint/bad.cs(5,18): error WHITESPACE: Fix whitespace formatting. [/tmp/lint/a.csproj]
/tmp/lint/bad.cs(9,1): warning IDE0005: Using directive is unnecessary. [/tmp/lint/a.csproj]
""",
    ),
    "CSHARP_ROSLYNATOR": (
        2,
        0,
        """\
  bad_02.cs(10,17): warning CS0219: The variable 'value' is assigned but never used
  bad_02.cs(11,17): warning CS0219: The variable 'other' is assigned but never used

2 CS0219 Variable is assigned but its value is never used

2 diagnostics found
""",
    ),
    "DART_DARTANALYZER": (
        2,
        0,
        """\
Analyzing dart_bad_1.dart, dart_bad_2.dart...

  error - dart_bad_1.dart:3:3 - Variables must be declared - missing_const
   info - dart_bad_2.dart:3:3 - Unnecessary new keyword - unnecessary_new

2 issues found.
""",
    ),
    "DOCKERFILE_HADOLINT": (
        4,
        0,
        """\
docker/bad/Containerfile:1 DL3007 warning: Using latest is prone to errors
docker/bad/Containerfile:3 DL3066 info: Non-numeric user-id may not be resolvable
docker/bad/Containerfile:9 SC2086 style: Double quote to prevent globbing
docker/bad/Dockerfile:3:1 unexpected 'F'
expecting '#', ADD, ARG, CMD, COPY, ENTRYPOINT, ENV, EXPOSE, FROM or USER
""",
    ),
    "EDITORCONFIG_EDITORCONFIG_CHECKER": (
        3898,
        0,
        "bad.ext:\n\t1-3: wrong amount of left-padding spaces(want multiple of 4)\n"
        "\n3898 errors found\n",
    ),
    "ENV_DOTENV_LINTER": (
        3,
        0,
        """\
Checking env/bad/env_bad_1.env
env/bad/env_bad_1.env:3 UnorderedKey: The DB-NAME key should go before the LEVEL key
env/bad/env_bad_1.env:4 LowercaseKey: The DEbUG_hTTP key should be in uppercase

Checking env/env_fix_1.env
env/env_fix_1.env:1 LowercaseKey: The db_name key should be in uppercase

Found 3 problems
""",
    ),
    "GO_GOLANGCI_LINT": (
        3,
        0,
        """\
golang_bad_01.go:7:2: ineffectual assignment to value (ineffassign)
golang_bad_01.go:10:2: printf: fmt.Printf format %d has arg "text" (govet)
golang_bad_02.go:3:6: func unusedHelper is unused (unused)
3 issues:
* govet: 1
* ineffassign: 1
* unused: 1
""",
    ),
    "GO_REVIVE": (
        2,
        0,
        """\
golang/bad/golang_bad_02.go:1:1: should have a package comment
copypaste/bad/copypaste_bad_2.go:8:1: exported function ShortestPath should have comment
""",
    ),
    "GROOVY_NPM_GROOVY_LINT": (
        2,
        0,
        """\
/tmp/lint/groovy/bad/groovy_bad_01.groovy
  4     error    Unexpected input: '$' @ line 4, column 16.

npm-groovy-lint results in 7 linted files:
│ 0       │ 'Error'   │ 2           │
│ 1       │ 'Warning' │ 1           │
Failure: 2 error(s) have been found
""",
    ),
    "JAVASCRIPT_STANDARD": (
        2,
        1,
        """\
standard: Use JavaScript Standard Style (https://standardjs.com)
standard: Run `standard --fix` to automatically fix some problems.
  /tmp/lint/dependencies/eslint.config.js:1:51: Extra semicolon. (semi)
  /tmp/lint/typescript/eslint.config.js:31:6: Unexpected trailing comma. (comma-dangle)
  /tmp/lint/.a.js:0:0: File ignored by default. (null) (warning)
""",
    ),
    "JAVA_PMD": (
        7,
        0,
        """\
java/bad/java_bad_1.java:1:\tNoPackage:\tAll classes must belong to a named package
LoosePackageCoupling\t-\tNo packages or classes specified
[INFO] Found 7 violations.
""",
    ),
    "JSON_JSONLINT": (
        2,
        0,
        """\
File: typescript/good/tsconfig.json
Parse error on line 9, column 3:
..."good_2.ts",  ]}
----------------------^
Trailing comma in array

File: json/bad/json_bad_1.json
Parse error on line 1, column 17:
{"name": "demo",}
----------------^
Trailing comma in object
""",
    ),
    "JSON_NPM_PACKAGE_JSON_LINT": (
        2,
        0,
        """
./package.json
ERROR description-type - node: description - Type should be a string
ERROR require-version - node: version - version is required
2 errors
""",
    ),
    "JSON_PRETTIER": (
        3,
        0,
        """\
[warn] jsxBracketSameLine is deprecated.
Checking formatting...
[warn] arm/arm_bad_1.json
[warn] arm/arm_good_1.json
[error] json_jsonlint/bad/json_bad_1.json: SyntaxError: Unexpected token (8:5)
[error]    6 |     "level": 'ignore',
[error] >  8 |     "spaces": 0
[warn] Code style issues found in 2 files. Run Prettier with --write to fix.
Error occurred when checking code style in the above file.
""",
    ),
    "JSON_V8R": (
        4,
        0,
        """\
✖ bad/actionlint_bad_1.yml is invalid

bad/actionlint_bad_1.yml#/on must be string
bad/actionlint_bad_1.yml#/on/push must NOT have additional properties, found 'branch'
✔ good/actionlint_good_1.yml is valid

✖ kubernetes_helm/bad/Chart.yaml is invalid

kubernetes_helm/bad/Chart.yaml# must have required property 'version'
docs/multi.yaml[1]# must be object

""",
    ),
    "KUBERNETES_HELM": (
        3,
        2,
        """\
==> Linting .
[ERROR] Chart.yaml: version is required
[INFO] Chart.yaml: icon is recommended
[INFO] values.yaml: file does not exist
[ERROR] templates/: validation: chart.metadata.version is required
[ERROR] : unable to load chart
    validation: chart.metadata.version is required

Error: 1 chart(s) linted, 1 chart(s) failed
""",
    ),
    "KUBERNETES_KUBESCAPE": (
        8,
        0,
        """\
│ Control name              │ Resources │ View details                         │
├───────────────────────────┼───────────┼──────────────────────────────────────┤
│ Configured liveness probe │     3     │ $ kubescape scan control C-0056 . -v │
│ Naked pods                │     1     │ $ kubescape scan control C-0073 . -v │

│ Automatic mapping         │     4     │ $ kubescape scan control C-0034 . -v │
""",
    ),
    "LUA_LUACHECK": (
        5,
        0,
        """\
Checking bad/lua_bad_1.lua                        1 error

    bad/lua_bad_1.lua:10:1: expected 'end' (to close 'function' on line 7) near <eof>

Total: 4 warnings / 1 error in 4 files
""",
    ),
    "LUA_STYLUA": (
        2,
        0,
        """\
Diff in lua/a.lua:
1        |-local a=1
    1    |+local a = 1
error: could not format file lua/b.lua: error parsing: unexpected token (9:4 to 9:26)
""",
    ),
    "MARKDOWN_MARKDOWN_TABLE_FORMATTER": (
        2,
        0,
        "2 files contain markdown tables to format:\n- docs/a.md\n- docs/b.md\n",
    ),
    "MARKDOWN_RUMDL": (
        2,
        0,
        """\
a.md:1:1: [MD041] First line in file should be a level 1 heading
b.md:4:1: [MD012] Multiple consecutive blank lines [*]

Issues: Found 2 issues in 2/3 files (12ms)
Run `rumdl fmt` to automatically fix 1 of the 2 issues
""",
    ),
    "PHP_PHPCS": (
        11,
        1,
        """\
FILE: /tmp/lint/php/bad/php_bad_1.php
FOUND 7 ERRORS AFFECTING 1 LINE
 3 | ERROR | [x] Expected at least 1 space before "-"; 0 found

FILE: /tmp/lint/php/bad/php_bad_2.php
FOUND 4 ERRORS AND 1 WARNING AFFECTING 4 LINES
  1 | WARNING | [ ] A file should declare new symbols
""",
    ),
    "PHP_PHPCSFIXER": (
        3,
        0,
        """\
   1) ./php/fix/php_fix_1.php (braces_position, indentation_type)
Found 1 of 5 files that can be fixed in 0.006 seconds, 16.00 MB memory used

Files that were not fixed due to errors reported during linting before fixing:
   1) ./php/bad/php_bad_1.php
   2) ./php/bad/php_bad_2.php
""",
    ),
    "PHP_PHPLINT": (
        2,
        0,
        """\
.EE...
 [ERROR] 6 files, 2 failures

1. /tmp/lint/php/bad/php_bad_1.php:3
 unexpected identifier "pe98y" in line 3
""",
    ),
    "POWERSHELL_POWERSHELL_FORMATTER": (
        1,
        0,
        "Invoke-Formatter: Cannot bind argument to parameter\nLine |\n   2 | ...\n",
    ),
    "PROTOBUF_PROTOLINT": (
        2,
        0,
        """\
[protobuf/bad/protobuf_bad_1.proto:8:1] The order of Import is invalid.
[protobuf/bad/protobuf_bad_2.proto:47:5] RPC name "search" must be UpperCamelCase
""",
    ),
    "PYTHON_BANDIT": (
        2,
        0,
        """\
>> Issue: [B506:yaml_load] Use of unsafe yaml load.
   Severity: Medium   Confidence: High
   Location: api/patchwork/cache.py:16:15
--------------------------------------------------
>> Issue: [B311:blacklist] Standard pseudo-random generators are not suitable.
   Severity: Low   Confidence: High
   Location: api/patchwork/github_client.py:19:11
--------------------------------------------------
""",
    ),
    "PYTHON_BLACK": (
        3,
        0,
        """\
--- src/app.py\t2026-12-26 01:10:03.514443+00:00
+++ src/app.py\t2026-12-26 01:17:16.989900+00:00
@@ -1 +1 @@
-a=1
+a = 1
would reformat src/app.py
error: cannot parse: python/bad/python_bad_1.py:15:23
    if github_token is None
                          ^
ParseError: bad input
error: cannot format old.py: Cannot parse: 1:2: x =

Oh no!
1 file would be reformatted, 2 files would fail to reformat.
""",
    ),
    "PYTHON_ISORT": (
        2,
        0,
        """\
ERROR: /tmp/lint/a.py Imports are incorrectly sorted and/or formatted.
--- /tmp/lint/a.py:before\t2026-11-21 22:24:17.634541
+++ /tmp/lint/a.py:after\t2026-11-21 22:24:18.608797
@@ -1,2 +1,2 @@
+import os
 import sys
-import os
ERROR: /tmp/lint/b.py Imports are incorrectly sorted and/or formatted.
--- /tmp/lint/b.py:before\t2026-11-21 22:24:17.634541
+++ /tmp/lint/b.py:after\t2026-11-21 22:24:18.608797
@@ -1,2 +1,2 @@
+import re
 import sys
-import re
""",
    ),
    "PYTHON_RUFF_FORMAT": (
        2,
        0,
        """\
invalid-syntax: Expected `:`, found newline
  --> bad/python_bad_1.py:15:24
   |
15 |     if github_token is None
   |                            ^

unformatted: File would be reformatted
 --> fix/python_fix_1.py:1:8
  |

1 file would be reformatted
""",
    ),
    "RAKU_RAKU": (
        1,
        0,
        """\
===SORRY!=== Error while compiling /tmp/lint/raku_bad_1.raku
Variable '$foo' is not declared. Did you mean '@foo'?
at /tmp/lint/raku_bad_1.raku:4
------> <BOL><HERE>$foo[1] = 42
""",
    ),
    "REPOSITORY_BETTERLEAKS": (17, 0, "12:00AM WRN leaks found: 17\n"),
    "REPOSITORY_GIT_DIFF": (
        2,
        0,
        """\
git_diff/a.txt:1: leftover conflict marker
git_diff/b.txt:5: trailing whitespace.
+some text
""",
    ),
    "REPOSITORY_KINGFISHER": (
        2,
        0,
        """\
GITHUB-PAT => [BETTERLEAKS.GITHUB-PAT]
 |Finding.........: [REDACTED:27fc3751]
 |Fingerprint.....: 17998092241030345774

PRIVATE-KEY => [BETTERLEAKS.PRIVATE-KEY]
 |Finding.........: [REDACTED:0a4224e6]
 |Path............: ./repository_kingfisher/bad/kingfisher_bad_03.txt

 |Findings....................: 2
""",
    ),
    "REPOSITORY_SECRETLINT": (
        16,
        0,
        "  3:16  error  [GITHUB_TOKEN] found GitHub Token(****)\n\n"
        "✖ 16 problems (16 errors, 0 warnings, 0 infos)\n",
    ),
    "REPOSITORY_SYFT": (
        1,
        0,
        "[0000] ERROR could not determine source\n[0001] error 2\n",
    ),
    "REPOSITORY_TRIVY": (
        70,
        0,
        """\
trivy/bad/package-lock.json (npm)
=================================
Total: 64 (UNKNOWN: 0, LOW: 1, MEDIUM: 19, HIGH: 41, CRITICAL: 3)

docker/bad/Containerfile (dockerfile)
=====================================
Tests: 26 (SUCCESSES: 20, FAILURES: 6)
Failures: 6 (UNKNOWN: 0, LOW: 2, MEDIUM: 1, HIGH: 1, CRITICAL: 2)
""",
    ),
    "REPOSITORY_TRIVY_SBOM": (1, 0, "FATAL Fatal error\n - fs scan error\n"),
    "REPOSITORY_TRUFFLEHOG": (
        2,
        0,
        """\
✅ Found verified result 🐷🔑
Detector Type: URI
File: repository_trufflehog/bad/bad_02.keys

Found unverified result 🐷🔑❓
Detector Type: URI
File: repository_trufflehog/bad/bad_01.keys
""",
    ),
    "ROBOTFRAMEWORK_ROBOCOP": (
        36,
        0,
        """\
robotframework/bad/file_bad_01.robot:1:1 DOC03 Missing documentation in suite

Found 36 issues.
6 fixable with the '--fix' option.
""",
    ),
    "RST_RSTCHECK": (
        2,
        0,
        """\
rst/bad/rst_bad_1.rst:2: (WARNING/2) Title underline too short.
rst/bad/rst_bad_2.rst:2: (ERROR/3) Unknown directive type "foo".
Error! Issues detected.
""",
    ),
    "RST_RST_LINT": (
        2,
        0,
        """\
WARNING rst/bad/rst_bad_1.rst:2 Title underline too short.
ERROR rst/bad/rst_bad_2.rst:12 Unknown directive type "foo".
""",
    ),
    "RUBY_RUBOCOP": (
        2,
        0,
        """\
ruby/bad/ruby_bad_1.rb:11:32: C: [Correctable] Layout/SpaceInsideParens: Space inside.
File.open('/tmp/urls.txt', "w" ) do |file|
                              ^
ruby/bad/ruby_bad_1.rb:14:5: W: Lint/UselessAssignment: Useless assignment.

7 files inspected, 2 offenses detected
""",
    ),
    "RUST_CLIPPY": (
        2,
        0,
        """\
    Checking megalinter v1.0.0 (/tmp/lint/rust/bad)
error[E0308]: mismatched types
 --> rust_bad_1.rs:6:22
warning: unused variable: `other`
error: this loop never actually loops
 --> rust_bad_1.rs:7:24
error: aborting due to 2 previous errors; 1 warning emitted

error: could not compile `megalinter` (lib) due to 2 previous errors
""",
    ),
    "R_LINTR": (
        2,
        0,
        """\
/tmp/lint/r/r_bad_1.r:8:3: style: [assignment_linter] Use <- for assignment, not =.
f = function (x,y = 1){}
  ^
/tmp/lint/r/r_bad_2.r:56:1: warning: [object_usage_linter] no visible binding.
""",
    ),
    "SCALA_SCALAFIX": (
        2,
        0,
        """\
Downloaded 1 missing file(s) / 60
/tmp/lint/scala/bad/a.scala:3:34: error: [DisableSyntax.noSemicolons] no semicolons
        println("Hello");
                        ^
/tmp/lint/scala/bad/b.scala:4:5: error: [DisableSyntax.var] mutable state
""",
    ),
    "SNAKEMAKE_LINT": (
        2,
        0,
        """\
Lints for rule simulation (line 5, /tmp/lint/snakemake/snakemake_bad_1.smk):
    * No log directive defined:
      Without a log directive, all output will be printed to the terminal.
      Also see:
      https://snakemake.readthedocs.io/en/stable/snakefiles/rules.html#log-files
    * Specify a conda environment or container for each rule.:
      This way, the used software for each specific step is documented.
""",
    ),
    "SNAKEMAKE_SNAKEFMT": (
        1,
        0,
        """\
=====> Diff for rules/a.smk <=====

--- original
+++ new
@@ -1,4 +1,7 @@
 rule a:
-    input: "a"

[INFO] 1 file(s) would be changed
""",
    ),
    "TERRAFORM_TERRAFORM_FMT": (
        2,
        0,
        FMT_DIFF.format("modules/a.tf") + FMT_DIFF.format("modules/b.tf"),
    ),
    "TERRAFORM_TERRAGRUNT": (
        2,
        0,
        """\
01:27:08.312 INFO   TIP (debugging-docs): For help troubleshooting errors
01:27:08.312 ERROR  File '/tmp/lint/bad/terragrunt_bad_1.hcl' needs formatting
01:27:08.571 ERROR  File '/tmp/lint/bad/terragrunt_bad_2.hcl' needs formatting
""",
    ),
    "TERRAFORM_TOFU_FMT": (
        2,
        0,
        FMT_DIFF.format("modules/a.tofu") + FMT_DIFF.format("modules/b.tofu"),
    ),
    "XML_XMLLINT": (
        2,
        0,
        """\
bad/xml_bad_1.xml:7: parser error : Premature end of data in tag note line 6

^
bad/xsd_bad_1.xsd:6: namespace error : Namespace prefix xs on element is not defined
    <xs:element name="note">
""",
    ),
}
# Linters sharing the definition of another one
SAME_OUTPUTS = {
    "JAVASCRIPT_PRETTIER": "JSON_PRETTIER",
    "TYPESCRIPT_PRETTIER": "JSON_PRETTIER",
    "YAML_PRETTIER": "JSON_PRETTIER",
    "YAML_V8R": "JSON_V8R",
}


class ErrorsCountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config.init_config("build")
        cls.linters = {
            linter.name: linter
            for linter in linter_factory.list_all_linters({"request_id": "build"})
            if linter.disabled is not True
        }

    # The others count one error by failure, or have their own class to count
    def linters_counting_sarif(self):
        return {
            name: linter
            for name, linter in self.linters.items()
            if linter.cli_lint_errors_count != "single_error"
            and type(linter).get_total_number_errors is Linter.get_total_number_errors
        }

    # State of a linter that just ran
    def run_linter(self, linter, output_sarif=False, return_code=1):
        linter.workspace = WORKSPACE
        linter.output_sarif = output_sarif
        linter.sarif_output_file = None
        linter.sarif_default_output_file = None
        linter.last_return_code = return_code
        linter.status = "success" if return_code == 0 else "error"
        return linter

    def count(self, linter, stdout):
        return (
            linter.get_total_number_errors(stdout),
            linter.get_total_number_warnings(stdout),
        )

    def build_linter(self, return_code=1, output_sarif=False, **properties):
        linter = Linter({"request_id": "build"}, {})
        linter.linter_name = "demo"
        for name, value in properties.items():
            setattr(linter, name, value)
        return self.run_linter(linter, output_sarif, return_code)

    def test_every_active_linter_can_count_its_errors(self):
        linters = linter_factory.list_linters_without_errors_count(
            {"request_id": "build"}
        )
        self.assertEqual(
            [linter.name for linter in linters],
            [],
            "These linters can not count their errors: declare cli_lint_errors_count "
            "in their descriptor",
        )

    def test_every_active_linter_has_a_usable_count(self):
        self.assertGreater(len(self.linters), 100)
        for name, linter in self.linters.items():
            with self.subTest(linter=name):
                self.assertLessEqual(
                    set(linter.cli_lint_errors_levels), set(SARIF_LEVELS)
                )
                for kind in ("errors", "warnings"):
                    mode = getattr(linter, f"cli_lint_{kind}_count")
                    if mode not in ("regex_number", "regex_sum", "regex_count"):
                        continue
                    regex = linter.get_regex(getattr(linter, f"cli_lint_{kind}_regex"))
                    if mode != "regex_count":
                        # The number is read from the first group
                        self.assertEqual(re.compile(regex).groups, 1)
                    # A match on nothing would count every character
                    self.assertIsNone(re.search(regex, ""))

    def test_every_active_linter_counts_its_sarif_errors(self):
        stdout = json.dumps(sarif_log(["error", "error", "error"]))
        for name, linter in self.linters_counting_sarif().items():
            with self.subTest(linter=name):
                self.run_linter(linter, output_sarif=True)
                self.assertEqual(self.count(linter, stdout), (3, 0))

    # A SARIF result is counted once, as an error or as a warning
    def test_every_active_linter_counts_each_sarif_result_once(self):
        stdout = json.dumps(sarif_log(["error", "warning", "note", None]))
        for name, linter in self.linters_counting_sarif().items():
            with self.subTest(linter=name):
                self.run_linter(linter, output_sarif=True)
                self.assertEqual(sum(self.count(linter, stdout)), 4)

    def test_linters_count_the_errors_of_their_output(self):
        for name in [*FAILED_OUTPUTS, *SAME_OUTPUTS]:
            errors, warnings, stdout = FAILED_OUTPUTS[SAME_OUTPUTS.get(name, name)]
            linter = self.run_linter(self.linters[name])
            # With \r\n too, as linters write it on Windows
            for output in (stdout, stdout.replace("\n", "\r\n")):
                with self.subTest(linter=name):
                    self.assertEqual(self.count(linter, output), (errors, warnings))

    # The problems fixed with APPLY_FIXES are not errors anymore
    def test_fixed_problems_are_not_counted(self):
        outputs = {
            "MARKDOWN_RUMDL": """\
a.md:1:1: [MD041] First line in file should be a level 1 heading
a.md:4:1: [MD012] Multiple consecutive blank lines [fixed]
b.md:1:1: [MD041] First line in file should be a level 1 heading

Fixed: Fixed 1/3 issues in 1 file (12ms)
""",
            "RUBY_RUBOCOP": """\
a.rb:1:1: C: [Corrected] Style/StringLiterals: Prefer single-quoted strings.
a.rb:2:5: W: Lint/UselessAssignment: Useless assignment.
a.rb:3:5: C: [Correctable] Style/NumericPredicate: Use zero?.

1 file inspected, 3 offenses detected, 1 offense corrected
""",
        }
        for name, stdout in outputs.items():
            for output in (stdout, stdout.replace("\n", "\r\n")):
                with self.subTest(linter=name):
                    linter = self.run_linter(self.linters[name])
                    self.assertEqual(self.count(linter, output), (2, 0))

    # php-cs-fixer pads the number of each file to 4 characters
    def test_php_cs_fixer_counts_more_than_999_files(self):
        stdout = "".join(
            f"{number:4d}) src/file_{number}.php (braces_position)\n"
            for number in range(1, 1502)
        )
        linter = self.run_linter(self.linters["PHP_PHPCSFIXER"])
        self.assertEqual(self.count(linter, stdout), (1501, 0))

    # The same findings give the same numbers with and without SARIF_REPORTER
    def test_converted_outputs_give_the_same_numbers_in_sarif(self):
        converted = 0
        for name in [*FAILED_OUTPUTS, *SAME_OUTPUTS]:
            linter = self.linters[name]
            # The SARIF of these linters is read from their default output
            if linter.cli_lint_errors_count != "sarif_conversion" and (
                len(linter.cli_sarif_args) > 0
                or not (linter.sarif_text_regex or linter.sarif_unified_diff)
            ):
                continue
            converted += 1
            errors, warnings, stdout = FAILED_OUTPUTS[SAME_OUTPUTS.get(name, name)]
            with self.subTest(linter=name):
                self.run_linter(linter, output_sarif=True)
                sarif = linter.convert_output_to_sarif(stdout).build_sarif_output()
                self.assertEqual(sarif_schema.list_sarif_schema_errors(sarif), [])
                self.assertEqual(
                    self.count(linter, json.dumps(sarif)), (errors, warnings)
                )
        self.assertGreater(converted, 20)

    # A linter counting with the conversion of its output is always tested here
    def test_every_converted_output_has_an_example(self):
        self.assertEqual(
            [
                name
                for name, linter in self.linters.items()
                if linter.cli_lint_errors_count == "sarif_conversion"
                and name not in FAILED_OUTPUTS
                and name not in SAME_OUTPUTS
            ],
            [],
        )

    # These linters fail whatever the severity of their findings
    def test_linters_failing_on_warnings_give_the_same_number_in_sarif(self):
        stdout = json.dumps(sarif_log(["error", "warning", "warning", "note"]))
        for name in ("ACTION_ZIZMOR", "PYTHON_BANDIT"):
            with self.subTest(linter=name):
                linter = self.run_linter(self.linters[name], output_sarif=True)
                self.assertEqual(self.count(linter, stdout), (4, 0))

    def test_nothing_counted_in_a_failure_is_one_error(self):
        for name in FAILED_OUTPUTS:
            with self.subTest(linter=name):
                linter = self.run_linter(self.linters[name])
                self.assertEqual(self.count(linter, "Segmentation fault\n"), (1, 0))

    def test_warnings_of_a_successful_conversion_do_not_change_the_status(self):
        linter = self.build_linter(
            return_code=0,
            cli_lint_errors_count="sarif_conversion",
            sarif_text_regex=r"^(?P<severity>[EW]) (?P<path>\S+): (?P<message>.+)$",
            sarif_text_levels={"W": "warning"},
        )
        self.assertEqual(self.count(linter, "W a.py: unused\n"), (0, 0))
        self.run_linter(linter)
        self.assertEqual(self.count(linter, "W a.py: unused\nE b.py: bad\n"), (1, 1))

    def test_errors_levels_apply_only_to_a_failure(self):
        stdout = json.dumps(sarif_log(["error", "warning", "note"]))
        cases = [
            (1, ["error"], (1, 2)),
            (1, ["warning"], (2, 1)),
            (1, SARIF_LEVELS, (3, 0)),
            (0, SARIF_LEVELS, (1, 2)),
        ]
        for return_code, levels, expected in cases:
            with self.subTest(return_code=return_code, levels=levels):
                linter = self.build_linter(
                    return_code, True, cli_lint_errors_levels=levels
                )
                self.assertEqual(self.count(linter, stdout), expected)

    # Kubescape and lintr results have no level: the one of their rule is used
    def test_sarif_result_without_level_is_not_counted_twice(self):
        sarif = sarif_log([None, None, None])
        sarif["runs"][0]["tool"]["driver"]["rules"] = [
            {"id": "rule0", "defaultConfiguration": {"level": "error"}},
            {"id": "rule1", "defaultConfiguration": {"level": "note"}},
        ]
        linter = self.build_linter(output_sarif=True)
        self.assertEqual(self.count(linter, json.dumps(sarif)), (1, 2))

    def test_regex_modes(self):
        stdout = "a: 2 errors, 3 warnings\nb: 4 errors, 5 warnings\n"
        cases = {"regex_number": (2, 3), "regex_sum": (6, 8), "regex_count": (2, 2)}
        for mode, expected in cases.items():
            with self.subTest(mode=mode):
                linter = self.build_linter(
                    cli_lint_errors_count=mode,
                    cli_lint_errors_regex="([0-9]+) errors",
                    cli_lint_warnings_count=mode,
                    cli_lint_warnings_regex="([0-9]+) warnings",
                )
                self.assertEqual(self.count(linter, stdout), expected)

    # Plugins written when regex_sum always read the errors regex
    def test_regex_sum_of_warnings_without_warnings_regex(self):
        linter = self.build_linter(
            cli_lint_errors_count="regex_sum",
            cli_lint_errors_regex="([0-9]+) problems",
            cli_lint_warnings_count="regex_sum",
        )
        self.assertEqual(self.count(linter, "a: 2 problems\nb: 4 problems\n"), (6, 6))

    def test_single_error_in_both_modes(self):
        stdout = json.dumps(sarif_log(["error", "error"]))
        for output_sarif in (True, False):
            linter = self.build_linter(
                output_sarif=output_sarif, cli_lint_errors_count="single_error"
            )
            with self.assertNoLogs(level="WARNING"):
                self.assertEqual(linter.get_total_number_errors(stdout), 1)
            linter.status = "success"
            self.assertEqual(linter.get_total_number_errors(stdout), 0)

    def test_linter_that_can_not_count(self):
        cases = [
            ({}, False),
            ({"cli_lint_errors_count": "regex_count"}, False),
            ({"cli_lint_errors_count": "sarif_conversion"}, False),
            ({"cli_lint_errors_count": "single_error"}, True),
            ({"cli_lint_errors_count": "total_lines"}, True),
            (
                {"cli_lint_errors_count": "regex_sum", "cli_lint_errors_regex": "(1)"},
                True,
            ),
            (
                {
                    "cli_lint_errors_count": "sarif_conversion",
                    "sarif_unified_diff": True,
                },
                True,
            ),
        ]
        for properties, expected in cases:
            with self.subTest(properties=properties):
                linter = self.build_linter(**properties)
                self.assertIs(linter.can_count_errors(), expected)

    # The build fails on a linter of MegaLinter, not on the one of a plugin
    def test_list_linters_without_errors_count(self):
        linters = [
            self.build_linter(name="NEW_LINTER"),
            self.build_linter(name="DISABLED_LINTER", disabled=True),
            self.build_linter(name="PLUGIN_LINTER", is_plugin=True),
        ]
        with mock.patch.object(
            linter_factory, "list_all_linters", return_value=linters
        ):
            found = linter_factory.list_linters_without_errors_count()
        self.assertEqual([linter.name for linter in found], ["NEW_LINTER"])


def sarif_log(levels):
    results = []
    for index, level in enumerate(levels):
        result = {"ruleId": f"rule{index}", "message": {"text": "problem"}}
        if level is not None:
            result["level"] = level
        results.append(result)
    return {
        "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": "demo"}}, "results": results}],
    }


if __name__ == "__main__":
    unittest.main()
