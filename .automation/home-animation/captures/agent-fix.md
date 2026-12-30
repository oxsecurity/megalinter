# Coding agent fixing the errors of the demo pull request

Fixes made by a coding agent following the `megalinter-fix` skill on the `feature/weather-alerts`
branch of [oxsecurity/megalinter-demo](https://github.com/oxsecurity/megalinter-demo), pushed as
the `fix/megalinter-errors` branch. The diff is in `agent-fix.diff`, the run after the fixes in
`native-rerun.txt`.

## Prompt

fix the MegaLinter errors

## Steps

- Run MegaLinter natively: 5 linters fail, 2 report non blocking errors
- app/alerts.py: remove the unused import (ruff F401), replace the shell=True call by logging (bandit B602, B404), fix the typo (typos)
- config/alerts.yml: merge the duplicated levels key (yamllint key-duplicates)
- scripts/deploy.sh: quote the image tag (shellcheck SC2086)
- Dockerfile: remove the apt-get install of curl, that the service does not use (hadolint DL3008, DL3009, DL3015)
- README.md: fix the heading level (markdownlint MD001) and the typo (typos)
- Run MegaLinter natively again: all the linters pass
