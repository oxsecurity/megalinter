# Training e2e report, 2026-12-27, the course around the agentic delivery

Course branch: `refactor/agentic-delivery` ([megalinter-training#22](https://github.com/oxsecurity/megalinter-training/pull/22)).
MegaLinter version taught: beta. Agent: Claude Code in VS Code, Sonnet, permission mode auto, on Windows.
Fidelity F3 unless said otherwise. The practice repositories are throwaway public repositories.

The course was rewritten first: Level 1 embeds MegaLinter in the delivery of an existing repository (CI and
native), Level 2 tunes the setup, Level 3 teaches the advanced features. This walk validates the result.

## Result

| Lab          | Status      | Notes                                                                                               |
|:-------------|:------------|:----------------------------------------------------------------------------------------------------|
| 1.1          | READ (F1)   | The tools were already installed                                                                    |
| 1.2 to 1.6   | OK or FIXED | Level 1 audit passes. The creation of the fork was not walked: the repository was a standalone copy |
| 2.1 to 2.9   | OK or FIXED | Each audit passes                                                                                   |
| 2.10         | NOT COVERED | No Google AI Studio key                                                                             |
| 2.11 to 2.13 | OK or FIXED | Each audit passes                                                                                   |
| 3.1 to 3.6   | OK or FIXED | 3.6 audited with another name for the flavor repository                                             |
| 3.7          | NOT COVERED | No Grafana Cloud account made for tests                                                             |
| 3.8, 3.9     | OK or FIXED | Legacy repository made green in 8 pull requests, about 40 minutes                                   |

Announced times, measured again: 1 h 35, 4 h 55 and 5 h 20.

## Fixed in the course

- **Random failures and waiting removed**: grype (database downloaded at each run), tflint (plugins, GitHub
  rate limit), kubeconform and v8r (schemas of a website) are left out in Lab 1.3, with their reason
- **Pre-commands attached to one linter** (Labs 2.4 and 3.5): with a global `PRE_COMMANDS`, a native run
  installed packages in the Python of the learner once the repository was approved. The replay of Lab 2.4
  showed that "the `PRE_COMMANDS` of each linter" was still ambiguous: the lab now names the variables
- **Lab 2.8**: the approval of the repository is given by the learner in a terminal, a step of its own
- **Lab 2.12**: the prompt asks to check each setting in the documentation. Without it, the agent took a valid
  setting for an unknown one
- **Labs 3.8 and 3.9**: what to do after a commit of MegaLinter (pull it, push an empty commit), and why the
  legacy rollout sends nothing to the Security tab
- **Order of the steps**, found by the translators: Lab 1.3 leaves the linters out once the setup is done, and
  Lab 3.1 shows `EXTENDS` in the step that asks for it
- **Start state**: `AGENTS.md` asks to start each change from an up to date `main`
- **Pictures**: every picture that showed a removed linter, an old prompt or the old order of the labs was
  taken again

## Findings about MegaLinter, not fixed here

- `--native-setup <KEYS>` replaces the whole `NATIVE_LINTERS` list, where a learner expects an addition
- The message of the hooks, "run: ... --approve-repo", is taken for a prompt injection by some agents
- The approval is asked again after each change of the configuration, which is frequent during a setup
- The `action.yml` of a custom flavor points to `:latest`, but a build from the beta publishes `:beta` only
- The documentation of `POST_COMMANDS` does not say that the reports do not exist yet when they run
- Native mode ignores a remote `EXTENDS` until the commands of the repository are trusted: the log says it, but
  the run still ends with "Successfully linted all files without errors"

## Not fixed, and why

- **The workflow of the course that greets the pull requests of forks fails at startup** since early December:
  GitHub restricts `pull_request_target` by default, and the change is a policy of the repository settings
- An unmentioned `KUBERNETES_KUBECONFORM` is still in the native list of one picture of Lab 3.5

## What this run did not cover

- Labs 2.10 and 3.7, the creation of the fork, the click on the Actions banner, and the other agents
- French and Spanish: checked for structure, pills and content against the English page, not walked
- An agent is not a beginner, and one walk does not tell how much the answers of the agent vary
