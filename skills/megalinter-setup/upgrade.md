# Upgrade MegaLinter

Loaded from step 2 of `SKILL.md` when the repository already has a MegaLinter configuration. When the user only asks to update the MegaLinter skills, go straight to section 5, and do not offer the README badge.

After the last section, continue with step 3 of `SKILL.md` up to its wrap up. It includes the offer of a **MegaLinter badge** in the README (step 5b), also when the repository was already up to date.

## 1. Upgrade the configuration

Note the version the repository uses now (`MEGALINTER_VERSION`, the image tags and the action versions of the CI files), then upgrade it:

```bash
npx mega-linter-runner@latest --upgrade --no-prompt
```

Keep `@latest`: the runner upgrades to the major version **it was released with**, so an older one installed or cached on the machine would leave the repository on an older MegaLinter. Use `@beta` instead when `MEGALINTER_VERSION` is `beta`.

`--upgrade` migrates every MegaLinter reference of the repository to the current major version: image tags and action versions in the CI workflow files, deprecated variable names, and the `MEGALINTER_VERSION` property of `.mega-linter.yml`.

## 2. Migrate the Docker image references to ghcr.io

<!-- MAJOR-RELEASE-IMPACTED (example tags below) -->
**Mandatory after `--upgrade`.** Since MegaLinter v9.5.0, images are **only published to GitHub Container Registry** (Docker Hub is frozen at v9.4.0), and `--upgrade` does NOT rewrite the registry: it normalizes references to the bare `oxsecurity/megalinter...` form. So always finish with this pass:

1. Search every CI/workflow file of the repository (`.github/workflows/*`, `.gitlab-ci.yml`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `Jenkinsfile`, `.drone.yml`, shell scripts...) for `oxsecurity/megalinter` occurrences.
2. Rewrite every occurrence used as a **Docker image** (after `image:`, `container:`, `services:`, `docker run`, `docker pull`, or any `oxsecurity/megalinter[-<flavor>]:<tag>` form, including `megalinter-only-*` standalone images and `docker.io/`-prefixed references) to the same reference prefixed with `ghcr.io/` — keep flavor and tag unchanged: `oxsecurity/megalinter-python:v11` becomes `ghcr.io/oxsecurity/megalinter-python:v11`.
3. Leave untouched: references already prefixed with `ghcr.io/`, GitHub Action references (`uses: oxsecurity/megalinter@...` — actions are not Docker images), and documentation URLs.

## 3. Apply the breaking changes

`--upgrade` updates the references, not the settings whose meaning changed. Read what changed since the version noted before the upgrade (`v9.` for a `v9` tag, `v9.4.` for `v9.4.0`):

```bash
curl -fsSL https://raw.githubusercontent.com/oxsecurity/megalinter/main/CHANGELOG.md |
  awk -v old='v9.' 'index($0, "## [" old) == 1 {end = 1} end {next} /^## \[/ {print; show = 0; next} /^- / {show = /^- (Breaking changes|Removed linters)/} show'
```

1. Ignore the `Unreleased` section, unless `MEGALINTER_VERSION` is `beta`.
2. For each entry, search the repository for the variables, linter keys and configuration files it names. Skip the entries that do not concern it.
3. Make the change the entry asks for. **Ask the user** when it is a choice (a replacement for a removed linter, new errors to fix or to accept) or when it weakens a protection.
4. Tell the user which entries concern the repository, what you changed, and what is left to do. Put it in the pull request description too.

Pay attention to the `<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN` thresholds: when a version counts errors differently, a threshold that passed can fail without any new error. Compare it with the count of the first run after the upgrade, and follow "When the first run is red" in step 6 of `SKILL.md`.

## 4. Native mode

### The repository does not use it yet: offer it

Native mode lints on the user's machine in seconds, without Docker. It is **optional**: the upgrade is complete without it. Offer it once, when all of this is true:

- `.mega-linter.yml` has no `NATIVE_LINTERS`
- the upgraded repository uses MegaLinter `v11` or later, or `beta`: v10 has no native mode
- the user did not already accept or refuse it in this conversation

Ask the user (a structured question when your platform has one):

- **CI only, as today**: nothing else changes
- **Add native mode**: a fast subset of the linters also runs on their machine, and on their commits if they want. CI keeps running every active linter

If they accept, follow the "Native mode" section of `SKILL.md`, which lets them choose the linters and the hooks. Its first lint can apply fixes: offer to commit the upgrade before, so that both stay easy to review. If they refuse, or when nobody can answer (non-interactive run), do not configure it, and only say in the wrap up that they can ask for it later.

### The repository already uses it: upgrade it

- **`NATIVE_VERSION` in `.mega-linter.yml`**: `--upgrade` does not change it. When it is defined, replace it with the latest version of the `megalinter` package on PyPI, between quotes. Never copy the version of the npm package: a beta has another format there, and is refused.

  ```bash
  curl -fsSL https://pypi.org/pypi/megalinter/json | grep -o '"version": *"[^"]*"' | head -1
  ```

  When it is not defined, native mode already follows its latest version: see "Same version as CI" in the Native mode section of `SKILL.md` before adding it.
- **Git hooks installed with `--install-hooks`**: they keep the version they were installed with. Run `<runner> --install-hooks` again with the same hooks (`<runner>` is defined in the Native mode section of `SKILL.md`), and tell the user that each teammate has to do it.
- **`.pre-commit-config.yaml`** with the `oxsecurity/megalinter` repository: update its `rev` to the newest tag, as described in the Native mode section of `SKILL.md`.

## 5. Upgrade the MegaLinter skills and sub-agents

The repository configuration is only half of the setup. The MegaLinter skills you are running, and the sub-agent
definitions they installed, were copied into the project (or the user profile) when they were added and **do not
update themselves** — so an upgraded repository can still be driven by guidance written for an older MegaLinter.
Refresh them whenever you run an upgrade, and whenever the user asks to update the MegaLinter skills.

**First determine how MegaLinter was installed**, because the two install modes update differently. Namespacing is
not a reliable signal: only some platforms prefix plugin skills with the plugin name (`megalinter:megalinter-setup`),
and no platform lets you query where a skill came from. Determine it from the filesystem, and ask the user when it
stays ambiguous:

| Evidence in the repository or user profile                                                                                  | Install mode |
|:----------------------------------------------------------------------------------------------------------------------------|:-------------|
| A MegaLinter plugin folder (`megalinter` under a `plugins/` directory of your platform)                                     | plugin       |
| `.claude/skills/megalinter*`, `.github/skills/megalinter*`, `.agents/skills/megalinter*` or the same under the user profile | skills       |
| Neither, or both                                                                                                            | ask the user |

**If it was installed as an agent plugin**, the skills CLI does not manage it: update the plugin instead, and skip the
rest of this section — the sub-agents are refreshed with it.

| Platform                 | Update command                                      |
|:-------------------------|:----------------------------------------------------|
| Claude Code              | `/plugin update megalinter@megalinter`              |
| Cursor                   | **Customize → Plugins**, then update **MegaLinter** |
| GitHub Copilot           | `copilot plugin install megalinter@megalinter`      |
| Codex                    | `codex plugin marketplace upgrade megalinter`       |
| Gemini CLI / Antigravity | `gemini extensions update megalinter`               |

Otherwise, check how they are installed:

```bash
npx skills list
```

MegaLinter entries show their install path and `Source`. A `local` source means the files are not managed by the
skills CLI (the MegaLinter repository's own `skills/` folder, or a manual copy): leave those alone and tell the user.

Otherwise update them, naming the skills explicitly — a bare `npx skills update` would also update every unrelated
skill installed in the project:

```bash
npx skills update megalinter megalinter-setup megalinter-check megalinter-fix -y
```

Add `-p` to restrict to project-level skills, or `-g` for the user-level ones, when both exist and only one should move.

If the update reports nothing to do (skills added with `--copy` are not always tracked), re-run the install command
instead — it overwrites the installed copies with the current version:

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -a <agent> -y
```

Then **refresh the sub-agents**: `skills update` rewrites the skill folders only, never the copies made into your
platform's agents folder (`.claude/agents/`, `.opencode/agent/`, `.github/agents/`). Re-apply step 4 of `SKILL.md` for the
three definitions so they match the refreshed skills, asking the user before overwriting any they customized.

Finally, note that **the skill you are currently executing may have just been rewritten**. After the refresh, re-read
`SKILL.md` and this file in this skill's directory, and continue from the updated instructions if they differ from what
you loaded.
