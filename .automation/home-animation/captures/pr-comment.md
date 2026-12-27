## ❌[MegaLinter](https://megalinter.io/10.2.0) analysis: [Error](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172)



| Descriptor    | Linter                                                                         | Files | Fixed |                                                                      Errors | Max errors | Warnings | Elapsed time |
|---------------|--------------------------------------------------------------------------------|------:|------:|----------------------------------------------------------------------------:|-----------:|---------:|-------------:|
| ❌ BASH       | [shellcheck](https://megalinter.io/10.2.0/descriptors/bash_shellcheck)         |     1 |       | [1](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        0.46s |
| ❌ DOCKERFILE | [hadolint](https://megalinter.io/10.2.0/descriptors/dockerfile_hadolint)       |     1 |       | [1](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        0.45s |
| ⚠️ MARKDOWN   | [markdownlint](https://megalinter.io/10.2.0/descriptors/markdown_markdownlint) |     1 |       | [1](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        0.43s |
| ❌ PYTHON     | [bandit](https://megalinter.io/10.2.0/descriptors/python_bandit)               |     1 |       | [2](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        1.13s |
| ❌ PYTHON     | [ruff](https://megalinter.io/10.2.0/descriptors/python_ruff)                   |     1 |       | [1](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        0.02s |
| ❌ YAML       | [yamllint](https://megalinter.io/10.2.0/descriptors/yaml_yamllint)             |     1 |       | [2](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172) |            |        0 |        0.54s |

## Detailed Issues

<details>
<summary>❌ PYTHON / bandit - 2 errors</summary>

```
Run started:2026-11-28 17:46:06.458631+00:00

Test results:
>> Issue: [B404:blacklist] Consider possible security implications associated with the subprocess module.
   Severity: Low   Confidence: High
   CWE: CWE-78 (https://cwe.mitre.org/data/definitions/78.html)
   More Info: https://bandit.readthedocs.io/en/1.9.4/blacklists/blacklist_imports.html#b404-import-subprocess
   Location: ./app/alerts.py:2:0
1 import os
2 import subprocess
3 

--------------------------------------------------
>> Issue: [B602:subprocess_popen_with_shell_equals_true] subprocess call with shell=True identified, security issue.
   Severity: High   Confidence: High
   CWE: CWE-78 (https://cwe.mitre.org/data/definitions/78.html)
   More Info: https://bandit.readthedocs.io/en/1.9.4/plugins/b602_subprocess_popen_with_shell_equals_true.html
   Location: ./app/alerts.py:8:4
7     message="Storm alert for %s: level %s" % (city,level)
8     subprocess.call("notify-team " + message, shell=True)
9     return message

--------------------------------------------------

Code scanned:
 Total lines of code: 6
 Total lines skipped (#nosec): 0
 Total potential issues skipped due to specifically being disabled (e.g., #nosec BXXX): 0

Run metrics:
 Total issues (by severity):
  Undefined: 0
  Low: 1
  Medium: 0
  High: 1
 Total issues (by confidence):
  Undefined: 0
  Low: 0
  Medium: 0
  High: 2
Files skipped (0):
```

</details>

<details>
<summary>❌ DOCKERFILE / hadolint - 1 error</summary>

```
Dockerfile:2 DL3008 warning: Pin versions in apt get install. Instead of `apt-get install <package>` use `apt-get install <package>=<version>`
Dockerfile:2 DL3009 info: Delete the apt lists (/var/lib/apt/lists) after installing something
Dockerfile:2 DL3015 info: Avoid additional packages by specifying `--no-install-recommends`
```

</details>

<details>
<summary>❌ PYTHON / ruff - 1 error</summary>

```
F401 [*] `os` imported but unused
 --> app/alerts.py:1:8
  |
1 | import os
  |        ^^
2 | import subprocess
  |
help: Remove unused import: `os`
  |
  - import os
1 | import subprocess
  |

Found 1 error.
[*] 1 fixable with `--fix`.
```

</details>

<details>
<summary>❌ BASH / shellcheck - 1 error</summary>

```
In scripts/deploy.sh line 5:
docker build -t weather:$IMAGE_TAG .
                        ^--------^ SC2086 (info): Double quote to prevent globbing and word splitting.

Did you mean:
docker build -t weather:"$IMAGE_TAG" .

For more information:
  https://www.shellcheck.net/wiki/SC2086 -- Double quote to prevent globbing ...
```

</details>

<details>
<summary>❌ YAML / yamllint - 2 errors</summary>

```
config/alerts.yml
  1:1       warning  missing document start "---"  (document-start)
  4:3       error    duplication of key "levels" in mapping  (key-duplicates)
```

</details>

<details>
<summary>⚠️ MARKDOWN / markdownlint - 1 error</summary>

```
README.md:15 error MD001/heading-increment Heading levels should only increment by one level at a time [Expected: h3; Actual: h4]
```

</details>

See detailed reports in [MegaLinter artifacts](https://github.com/oxsecurity/megalinter-demo/actions/runs/46172041172)
_Set `VALIDATE_ALL_CODEBASE: true` in mega-linter.yml to validate all sources, not only the diff_

[![MegaLinter is provided by OX Security](https://raw.githubusercontent.com/oxsecurity/megalinter/main/docs/assets/images/ox-banner-light.png)](https://www.ox.security/?ref=megalinter)
Show us your support by [**starring ⭐ the repository**](https://github.com/oxsecurity/megalinter)

<!-- megalinter: github-comment-reporter workflow='MegaLinter' jobid='megalinter' -->

