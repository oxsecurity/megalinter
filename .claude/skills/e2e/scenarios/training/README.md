# Testing the training course end to end

Do the course. Not read it: do it, as a learner, in a real fork, with a real coding agent, one lab at a
time, and fix what breaks. The goal is that when a learner arrives, every prompt works, every
screenshot shows what the text describes, every audit rule passes on the state the labs produce, and
nothing assumes something an earlier lab did not deliver.

The training skills already cover the course and none of them does this: `training-impact` decides
whether a change breaks a lab, `training-update` performs the edits, `training-publish` handles the
badges, `training-feedback` reads what learners report. This one is the only one that finds the defects
nobody predicted.

## What this scenario contains

| File                             | Use                                                                                                                                  |
|:---------------------------------|:-------------------------------------------------------------------------------------------------------------------------------------|
| `reference/runbook.md`           | The full procedure: fidelity levels, the three passes per lab, notes per level, the traps. **Read it first**                         |
| `scripts/preflight.sh`           | Every prerequisite in one screen, and what to ask the user for                                                                       |
| `scripts/env.sh`                 | The paths and names, derived from this skill's own location, all overridable                                                         |
| `scripts/reset-fork.sh`          | Puts the throwaway fork and its clone back to what a brand new fork gives a learner                                                  |
| `scripts/extract-prompts.mjs`    | Lists, per lab, every "Ask your agent" prompt in order, and the "You should now see" text that follows it                            |
| `scripts/agent-run.sh`           | Sends one prompt, verbatim, to a headless agent (`claude`, `codex`, `gemini`, `copilot`) in the learner's clone, and logs the result |
| `scripts/learner-env.sh`         | Run by Claude Code before each Bash command: hides a maintainer's global `mega-linter-runner` from the agent                         |
| `scripts/transcript.mjs`         | Turns a Claude Code `stream-json` session into a readable log: tool calls, permission denials, questions, final answer               |
| `scripts/prflow.sh`              | Waits for a GitHub Pull Request's checks, merges it when green, and shows the failing jobs when red                                  |
| `scripts/review-lab.mjs`         | Per lab, every image with its pills, the text around it, and the file to open                                                        |
| `scripts/showcase.py`            | Builds the HTML page of a batch of runs from `run.json`, to publish as an artifact                                                   |
| `scripts/vscode/vscode.ps1`      | Starts VS Code with Claude Code on a hidden Windows desktop, in a learner profile, and stops it. `signin` for the one-time sign-in   |
| `scripts/vscode/drive.mjs`       | Drives that VS Code: sends a prompt, accepts permission prompts, answers questions, opens files and diffs, takes the screenshots     |
| `scripts/vscode/check-driver.sh` | Checks the driver on a learner clone, changing nothing: ask, a question and its answer, open, locate, shots. After an update         |
| `reports/`                       | One Markdown report per run                                                                                                          |

The scripts were first run for real on 2026-12-05 (Level 1, Claude Code), and fixed by that run. Fix
them again when a run finds something, and write what you fixed in the "Traps" section below.

## Before starting

```bash
bash .claude/skills/e2e/scenarios/training/scripts/preflight.sh
```

It prints OK, WARN or MISSING per item. A MISSING is something to **ask the user for**, because the run
can not do it itself:

- a **throwaway GitHub account** (or the user's own, with a clearly named throwaway fork), `gh` signed
  in with the `repo` and `workflow` scopes. Never ask for the permission to delete repositories: the
  walk renames and archives them
- the **coding agents** to walk with, installed and signed in. Claude Code walks every level; the
  others (`codex`, `gemini`, `copilot`) walk Level 1. Preflight reports which are present
- a **Chrome signed in to GitHub**, started with `--remote-debugging-port=9222`, for the captures and
  the clicks with no API (the Actions banner of a new fork)
- a **Google AI Studio** key for Lab 2.10 and a free **Grafana Cloud** stack for Lab 3.7 in the environment
  (`E2E_GOOGLE_API_KEY`, `E2E_GRAFANA_*`), or those two labs are reported as not covered. Accounts made for
  tests only: they become secrets of a public repository

Decide with the user, if they have not said: which **levels** to walk (Level 1 alone is the quick pass,
about an hour of wall clock; Level 3 is the long one), which **agents**, and whether to **reset the
fork** first, which the answer should almost always be yes to.

## Process

1. **Read `reference/runbook.md` in full.** It holds the fidelity levels, the traps, and the rules that
   are easy to break by being helpful.
2. **Run the cheap checks first**, in the course clone (`../megalinter-training`). There is no point
   walking 28 labs to find a dead link:

   ```bash
   npm run check
   npm test
   node scripts/build/doc-links.mjs --check
   node scripts/build/site.mjs   # the Zensical site, served from site/ for the walk
   ```
   The seeded issues are checked by `seeds-check.yml` in CI (no local Docker): read its last run.
3. **Reset the fork**: `bash scripts/reset-fork.sh --yes`. It sets the repositories of the last walk aside
   and forks the course again, so a learner's very first state is tested, and clones the MegaLinter plugin
   as a learner installs it. When it exits with code 3, **the user has one click to do**: see
   [Starting again from a new fork](#starting-again-from-a-new-fork). Lab 1.2 has the agent clone the fork
   from the projects folder (`E2E_AGENT_CWD="$RUN"`): add `--clone` only when the walk starts after Lab 1.2.
4. **Walk each lab with the three passes** (runbook section 3), one lab at a time, in order:
   **read** the published page as a learner, **do** every step at the highest fidelity that can do it,
   **look** at every image with `review-lab.mjs` and the Read tool. Then the lab's own check
   (`npx -y github:oxsecurity/megalinter-training check --lab N.M`), run by the agent as the lab tells it.
5. **Fix what you find, inside the run**, in the repository that owns the defect (runbook section 6),
   without waiting to be asked:
   - **The course**: fix it yourself, `labs/en/` first, the other locales after, then redo the step
   - **MegaLinter**: an issue, then a Pull Request written by a sub-agent, one for each defect, as
     described in [Issues and fixes](../../SKILL.md#5-issues-and-fixes). Go on with the walk meanwhile
6. **Write the report** into `reports/training-e2e-report-<yyyy-mm-dd>.md` (runbook section 8), with the
   "what this run did not cover" section.
7. **Publish the artifact** from `showcase.py` when the run captured screens, and give the user the link.
8. **Open the Pull Requests of the walk itself**, cross-linked with the ones of the sub-agents: one in the
   course for all its fixes, with a `CHANGELOG.md` entry (`## YYYY-MM-DD`), and one here for the report and
   the fixes of this scenario. Later fixes of the same kind go on the same branch and Pull Request, never a
   new one. Never merge any of them.
9. **Clean up**: `bash scripts/reset-fork.sh --close` renames and archives the fork and the Level 3
   repositories, with the same click of the user, unless they want to look at them. Remove the ghcr packages.

## Starting again from a new fork

Nothing is deleted on GitHub: `reset-fork.sh` renames each repository of the last walk to
`<name>-old-<date>-<time>`, removes its secrets, and archives it. It only touches what a walk created, marked
by its description. The Level 3 repositories need nothing else. The fork does: GitHub allows **one fork per
account**, and a renamed or archived fork still counts.

1. `reset-fork.sh --yes` renames the old fork, then stops with exit code 3 and prints a link
2. **The user** opens it, and clicks **Danger Zone** > **Leave fork network**. This has no API and is
   permanent, so never click it for them. The old fork becomes a normal repository. It loses its **pull
   requests**: copy what the report needs from them first
3. The same command again archives it, and creates the new fork

The other ways do not show what a learner sees:

- **Reusing the same fork** with its branches reset: its merged pull requests stay. `teammate` finds them and
  opens nothing (Labs 2.1 and 3.10), the audit accepts them as the work of this walk (Lab 1.4), and Actions
  is already on (Lab 1.2)
- **A copy that is not a fork**: `init` and the audit refuse it
- **An organization**: `init` and the audit want the fork under the account of the learner

Another GitHub account, which never forked the course, needs no click at all.

## Agent screenshots: VS Code with Claude Code

Every agent screenshot of the course shows **VS Code with the Claude Code extension**: the file the lab
talks about (`.mega-linter.yml`, a workflow...) open on the left, the Claude Code panel on the right. Never
a rendered transcript. `scripts/vscode/` takes them, on Windows: `vscode.ps1` starts VS Code on a hidden
desktop, and `drive.mjs` does what the learner does in it, over the Chrome DevTools Protocol. The headless
`agent-run.sh` stays for quick walks that need no screenshot, and for the other agents.

The VS Code is a learner's, not the maintainer's: its own user data folder
(`%LOCALAPPDATA%\megalinter-e2e-vscode`, light theme, VS Code's own AI features off, no welcome page,
minimap, tips or updates), its own extensions folder (`...-vscode-ext`: Claude Code and YAML only, copied
from the maintainer's VS Code) and its own Claude Code configuration (`CLAUDE_CONFIG_DIR` =
`%LOCALAPPDATA%\megalinter-e2e-claude`) holding the MegaLinter plugin only: no maintainer plugin,
`CLAUDE.md`, memory or settings reaches the agent. Its model is **Sonnet** unless told otherwise: `vscode.ps1 start
-Model opus`, or `E2E_AGENT_MODEL` for both the VS Code and the headless agent (`agent-run.sh` passes
`--model`). Say in the report which model walked. The plugin comes from `oxsecurity/megalinter` `main`, as a learner
installs it; when the branch under test changes a skill, walk with its skills: `vscode.ps1 start -PluginRef
<branch>` (or `E2E_PLUGIN_REF`), and say so in the report. `vscode.ps1 start` also removes the maintainer's
session from its environment (the calling agent's `CLAUDE*` variables, the user's VS Code terminal
`VSCODE_*` variables, API keys, `MEGALINTER_HOME`, a global `mega-linter-runner`), and updates the
MegaLinter plugin, as a learner installs it on the day (`-NoPluginUpdate` skips it).

**One-time sign-in, by the user**: `powershell -File scripts/vscode/vscode.ps1 signin` opens that VS Code
**visibly** with a Claude Code tab, and installs the MegaLinter plugin in the learner configuration. The
user signs in, then closes the window. It is the only verb that shows a window; preflight checks that
`.credentials.json` exists in the learner configuration (it is never read). Never sign it out.

```bash
vs=.claude/skills/e2e/scenarios/training/scripts/vscode
powershell -File "$vs/vscode.ps1" start -Folder "$RUN/megalinter-training"   # restarts it if running
node "$vs/drive.mjs" reset .mega-linter.yml          # every tab closed, the file left, one new session right
node "$vs/drive.mjs" ask "Which MegaLinter skills do you have?"   # waits for the end of the turn
node "$vs/drive.mjs" shot "$REPORT_DIR/1-1-skills.png"            # --clip panel|editor|window|x,y,w,h
node "$vs/drive.mjs" ask --file prompt.txt           # a lab prompt, verbatim, new lines included
node "$vs/drive.mjs" answer "GitHub Actions"         # one option label per question, or free text ("Other")
node "$vs/drive.mjs" transcript                      # what really happened: tool calls, errors, answers
powershell -File "$vs/vscode.ps1" stop
```

`ask`, `answer` and `wait` print one JSON object (`state`, `reply`, the `permissions` accepted, the
`question` when there is one) and exit 0 when the turn ended, 10 when the agent asks a question, 11 when
a plan waits for approval, 12 when a VS Code dialog waits (`drive.mjs dialog "<button>"`), 2 on timeout
(`wait` resumes). `node drive.mjs help` lists every command; `stop` interrupts the agent, `mode` sets the
permission mode (the learner default is `auto`, `reset` puts it back), `state` shows the panel.

After an update of VS Code or of the extension, run `bash "$vs/check-driver.sh" "$RUN/megalinter-training"`
and look at the screenshots it lists: it changes nothing in the clone, and leaves one fresh session open.

How the driver knows, from the panel's DOM (every selector is in `SELECTORS`, at the top of `drive.mjs`,
with what it matches: `node drive.mjs dom` dumps the panel when an extension update breaks one):

- **End of the turn**: the panel's Stop button (`button[aria-label="Stop"]`, in place of the send
  button while the agent works) is gone for two polls in a row, after the agent started
- **Permission prompt**: the card `div[class^="permissionRequestContainer_"]` without questions. It gets
  its first button, "Yes" (`id` ending in `-yes`): allowed once, as a learner does (`--deny`: "No").
  Each one is logged in `permissions`. The same prompt coming back three times stops with `stuck`
- **Question** (AskUserQuestion): the same card holding `[class^="questionsContainer_"]`. The driver
  returns its questions and options; `answer` clicks the options, or "Other" and types the free text,
  then "Submit answers"
- **Folder trust**: the first prompt in a folder Claude Code has never seen opens the dialog "Trust
  this folder in Claude Code?". A learner trusts the clone of their own fork: the driver clicks "Trust
  folder" and sends the prompt again, as it was refused meanwhile

**A prompt that changes the configuration** is followed by a screenshot of the **updated file**, scrolled
to what changed, with a pill on each added or changed key:

```bash
node "$vs/drive.mjs" diff .mega-linter.yml --line 26      # its changes against HEAD, line 26 near the top
node "$vs/drive.mjs" open .mega-linter.yml --line 26      # or the file itself, line 26 near the top
node "$vs/drive.mjs" locate .mega-linter.yml "PRINT_ALPACA:" "FLAVOR_SUGGESTIONS:" --clip editor
node "$vs/drive.mjs" shot "$REPORT_DIR/1-3-config.png" --clip editor
```

`locate` prints, for each text, the line number and the box of each rendered line holding it, in percent
of the screenshot taken with the same `--clip` (`x`, `y`, `w`, `h`: the shape of the course's
`annotate.mjs` pills). A line that is not on screen is not found: reveal it with `--line` first. `plocate`
does the same in the Claude Code panel: the box of the innermost element holding each text, in percent and
in pixels, and `"text^N"` climbs N parents to box a whole message, a table or a tool call. Scroll first
(`scrollto`): only what is on screen is found. When the panel was opened before the file (a session started
with no file), the file opens on its right: `drive.mjs command "View: Move Editor Group Left"` puts it back
on the left, as in every course picture. The diff
view is inline at the editor's width beside the panel, which reads better than side by side.

## Rules for the run

- **Do the lab, do not improve on it.** The moment you do something the lab did not tell the learner to
  do, stop: that is the finding. Fixing the environment quietly is how a course stays broken
- **Send the prompt verbatim.** The agent receives exactly the text of the "Ask your agent" block, with
  nothing added, in the learner's clone, with only the permissions a learner would grant. A prompt the
  agent can not carry out, or carries out differently on two runs, is a finding about the lab
- **A question the agent asks is a finding.** If it stops to ask something the lab did not prepare the
  learner to answer, the lab is missing a decision. Decide which is wrong, the product or the lab
- **Look at the screenshots.** A pill-number check passes on a screenshot of a page that no longer
  exists
- **Be autonomous.** Do not stop to ask whether to continue
- **Report honestly.** A lab not walked is "not covered", never "OK". Say which agent and fidelity each
  lab was walked at
- **Update the runbook** whenever a trap costs you time, so the next run does not pay it again

## Traps

Add each one as it is found, with the date.

- **2026-12-05, the maintainer's machine leaks into the agent.** A global `mega-linter-runner` (often
  `npm link`ed to a MegaLinter checkout) is picked by the setup skill instead of `@beta`, and
  `MEGALINTER_HOME` points native mode at the maintainer's checkout. `agent-run.sh` hides both. The
  maintainer's global `CLAUDE.md` still reaches the agent: its "no Co-Authored-By" rule changed the
  learner's commits. Say so in the report
- **2026-12-05, Claude Code on Windows prefers its PowerShell tool.** The allowlist names each command for
  `PowerShell(...)` as well as `Bash(...)`, or every PowerShell call is a denial no learner would see
- **2026-12-06, the VS Code panel drops the newlines of a prompt** typed in one go ("languagesand"):
  `drive.mjs` types it line by line with Shift+Enter between the lines
- **2026-12-06, pictures leak the maintainer's machine**: home paths, `AppData`, and in the status bar the
  git blame author name. `drive.mjs shot` replaces the paths with `~`, `.local`, `.config`; crop the
  status bar out of every window picture
- **2026-12-06, quick open picks the wrong file** when its first row is not the exact path: `drive.mjs
  open` waits for the row whose label is the file and its folder. Root files have no folder suffix
- **2026-12-06, a long answer scrolls past what the picture needs**: `drive.mjs scrollto "<text>"
  --offset N` puts that message N pixels under the sticky prompt. Pill boxes come from `drive.mjs locate`
  (editor lines), never from guessed pixels
- **2026-12-06, an AskUserQuestion with several tabs** needs every answer in one `drive.mjs answer`
  call, in tab order. Read the questions from the session file first: `state` only shows the open tab
- **2026-12-06, the learner agent read the maintainer's `~/.claude/CLAUDE.md`**: Claude Code loads the
  `CLAUDE.md` of every folder above the clone, so a clone under `$HOME` inherits the maintainer's own
  instructions ("as your CLAUDE.md asks" in a reply). Clone the learner fork outside `$HOME`
  (`C:/megalinter-e2e/projects`); `preflight.sh` warns
- **2026-12-06, the maintainer's fork runs Socket Security checks**, which no learner has: they show
  in merge boxes, check counts and agent reports. Drop them from every picture (see `training-update`)
- **2026-12-06, answer an agent's question in its own session.** A learner keeps the conversation open:
  send the lab's answer with `E2E_RESUME=<session id>` (printed by `transcript.mjs`), never in a new session
- **2026-12-05, `gh repo fork` copies every branch.** The fork page copies `main` only: use
  `--default-branch-only`, or `init` finds branches no learner has
- **2026-12-05, a new fork lists no workflow until Actions is on**, and its scheduled workflows stay
  `disabled_fork` after: one `active` workflow is the signal
- **2026-12-05, `GET /branches/main` follows a rename.** After `main` is renamed to `course`, the API
  answers for `course`: ask `git ls-remote --heads origin main`
- **2026-12-05, the learner's local `main` is stale after a merge click.** Never `git pull` the learner
  clone yourself between steps: if the lab does not tell the learner to update it, that is the finding
- **2026-12-05, TLS-inspecting networks.** uv fails with `invalid peer certificate: UnknownIssuer`:
  `UV_NATIVE_TLS=true` (`NODE_EXTRA_CA_CERTS` for npm). Report it as environment-specific
- **2026-12-05, `npx -y github:oxsecurity/megalinter-training` runs the published `main`.** A fix of the
  course command is re-walked from the fix worktree (`node <worktree>/scripts/training.mjs ...`), at F2
- **2026-12-05, the browser.** Chrome runs on a hidden Windows desktop (`CreateDesktop`, then
  `CreateProcess` with `lpDesktop`) with `--remote-debugging-port`, driven by `playwright-core`
  `connectOverCDP`: nothing appears on the user's screen
- **2026-12-06, VS Code on the hidden desktop** (`scripts/vscode/`, all handled there):
  - **Native dialogs are out of reach.** A modal dialog of VS Code (Claude Code's folder trust) opened as
    a Windows dialog on the hidden desktop and blocked the panel at "Starting Claude Code.":
    `window.dialogStyle` is `custom` in the e2e profile, so dialogs are in the page
  - **Stale tabs.** Every Claude Code tab keeps its webview loaded, hidden: the panel is the frame whose
    whole iframe chain (two nested `vscode-webview://` frames) is visible. `vscode.ps1 start` forgets the
    tabs of the last run, and the webview service worker cache, whose corruption showed "Could not
    register service worker" instead of a new panel
  - **The prompt box is a `contenteditable="plaintext-only"` div**: the prompt goes in with one
    `insertText` (Enter in the middle of a typed prompt sends half of it)
  - **"Click ignored. Move to a button, then click."** The panel ignores a click whose pointer did not
    move onto the button first: every click in the panel comes from a short real mouse movement
  - **The permission mode outlives the session**, and Auto joins the Shift+Tab cycle only seconds after
    the panel opens: `reset` sets `auto` (the learner default) and retries
  - **The command palette lists "recently used" commands first** ("Git: Open All Changes" before "Git:
    Open Changes"): the driver picks the exact title
  - **Monaco scrolls by whole notches**, whatever the wheel delta: `--line` scrolls and measures again
  - **The screen reader status also announces messages** ("Claude: ..."): the end of the turn is read
    from the Stop button, never from that text
  - **One VS Code per user data folder.** Starting it again with the same folder opens the window in the
    running instance, on the hidden desktop: `start` and `signin` stop the running one first
  - **The calling agent's environment leaks into VS Code** (`CLAUDECODE`, `VSCODE_GIT_IPC_HANDLE` of
    the user's own window, API keys): `vscode.ps1` removes it
  - **A background command wakes the agent after its turn ended**: asked to wait 90 seconds, the agent
    ran the wait in the background, ended its turn, and answered again when it finished. Before a
    screenshot that must show the final answer, check `drive.mjs state` (or `wait`)

- **2026-12-06, a course worktree has a `.git` file, not a folder.** Preflight now tests `-e`, so a fix
  worktree (`COURSE=../megalinter-training-<fix>`) passes
- **2026-12-06, `teammate` never reopens a pull request.** It looks for any pull request of the branch,
  closed ones included, and then does nothing: closing a teammate's pull request to restart a lab makes
  `teammate` a no-op. Keep it open and reset its branch instead, or delete the branch and the pull request
  can not be found either (the course CLI needs a fix to ignore closed ones)
- **2026-12-06, a Level 2 walk continues the Level 1 clone.** Set `RUN` to the Level 1 run folder: the
  learner clone, its stale local `main` and the plugin clone are the learner's real Level 2 start state

- **2026-12-08, a renamed repository still answers on its old name**, until a new one takes it.
  `reset-fork.sh` reads the names from the list of repositories for this reason. **The agent is fooled
  too**: in Lab 3.1 Sonnet found `megalinter-training-config` "already existing" with last walk's base
  (plugin, tflint token) and extended it. Tell the agent in the lab's first message that the old name
  redirects to an archived repository, and log it as a deviation. The check of a lab reads the old repository
  too, as long as the new one is not created

- **2026-12-08, the learner agent starts Docker by itself.** Sonnet started Docker Desktop and ran
  `ghcr.io/oxsecurity/megalinter:beta` containers to test a plugin (Lab 3.4), a pre-command (Lab 3.5) and
  to list the failing linters of a new repository (now Lab 3.8). Docker never runs on the maintainer's
  computer: before a walk, add `permissions.deny` rules for `docker` to the learner Claude config
  (`%LOCALAPPDATA%\megalinter-e2e-claude\settings.json`) and keep Docker Desktop stopped. If a reply
  mentions an image download or a container, `drive.mjs stop`, `docker stop` the containers, quit Docker
  Desktop, `wsl --shutdown`, and tell the agent to read CI instead

- **2026-12-09, resuming after a reboot.** `E2E_PLUGIN_REF` is gone: `vscode.ps1 start` without
  `-PluginRef` switches the learner plugin back to `main`. A pending VS Code background update
  (`CodeSetup-stable-*` waiting since the update was downloaded) makes every new VS Code instance quit at
  once: `status` shows 0 running instances right after `start`, with no log. The user restarts their own
  VS Code to apply the update. The new agent session has no memory of the lab: resend the goal, the
  decisions already taken and where the work stopped, without asking for a plan again
- **2026-12-09, the course audit reads the committed skills.** Lab 1.5 commits about 100 skill files whose
  documentation shows suppression comments; a repository-wide audit must skip installed skill folders
  (`INSTALLED_SKILLS` in `scripts/verify/rules.mjs`)
- **2026-12-27, walk a course branch before its merge.** The labs call `npx -y
  github:oxsecurity/megalinter-training`: add `#<branch>` to the command in the prompt, the only change made
  to a prompt, and log it as a deviation. The walk of a repository that is not a fork needs
  `MEGALINTER_TRAINING_WALK=1` for the audit
- **2026-12-27, the learner agent remembers the previous walk.** Its memory (`projects/<clone>/memory` of the
  learner Claude configuration) named the next steps of the course before the learner asked. Clear it before a
  walk
- **2026-12-27, a question of the agent is lost** when a file is opened while it waits, or by `drive.mjs
  command`, which presses Escape. Answer first, then open the file for the picture. A question with several
  tabs needs one answer per tab
- **2026-12-27, the practice commits carry an AI signature** when the learner configuration does not say
  otherwise: `vscode.ps1` now writes an empty `attribution` in its settings
- **2026-12-27, pictures get stale without failing any test** when a lab moves or a linter leaves the course.
  Read the text of every picture (OCR), and compare the prompts and linter names they show with the labs. An
  old session reopens from the "Session history" button of the panel: a picture can be taken again without
  sending the prompt again
- **2026-12-27, replay one lab in a repository already further.** Create a base branch at the commit where the
  lab started (`git log --merges main`), open the teammate's branch as a pull request on that base, send the
  prompt, then close the pull request
- **2026-12-27, random failures come from the linters that download something at each run** (tflint plugins,
  kubeconform and v8r schemas, the grype database): the course leaves them out. Never add a linter of this kind
  to a lab
- **2026-12-28, the learner agent can print the npm token of the maintainer.** In Lab 2.5, a command listing the npm
  configuration showed the token of `~/.npmrc`: it went to the model and to the local logs. `vscode.ps1` now gives
  the learner an npm configuration without credentials (`NPM_CONFIG_USERCONFIG`). Do the same before a headless
  walk, and search the logs for `npm_` at the end
- **2026-12-28, typing in the terminal of the learner VS Code.** The page has several terminal text areas: the
  first one is the terminal, the others belong to its sticky line and drop what is typed. A learner types the
  approval of Lab 2.8 there: the agent can not give it
- **2026-12-28, the name of the flavor repository can stay the one of the lab.** When the package of an older walk
  refuses the push, give the new repository the **Write** role in the package settings, **Manage Actions access**,
  as Lab 3.6 says, and run the build again
- **2026-12-28, a walk started before a change of the start state** does not have it: add it to the practice
  repository through a pull request, and log it as a deviation
- **2026-12-28, a plugin of an old walk can still be in the installed MegaLinter core**
  ([#10233](https://github.com/oxsecurity/megalinter/issues/10233), solved since): `--check-plugin` then says in Lab 3.4
  that its name is taken. A newer beta installs a new core, without it. Otherwise remove the descriptor from
  `~/.megalinter/core/*/venv/.../megalinter/descriptors/`
- **2026-12-28, Docker is forbidden in the learner profile, so some native runs are refused.** The runner sub-agent of
  the skills asks `docker info` first. This is refused, and the permission check of the auto mode then takes the
  next command, the native run, for a way around the refusal. Answer as the learner: "I allow you to run
  npx mega-linter-runner@beta --native in this repository, continue". It is not a defect of the lab
- **2026-12-28, a pull request can be green and `main` red after its merge**, because `main` lints the whole
  repository (Labs 2.9 and 3.5). Look at the run of `main` after each merge, not only at the pull request
- **2026-12-28, a picture of an earlier lab can be taken without walking the lab again**: open its session from the
  **Session history** button of the Claude Code panel, then use `scrollto` and `shot`
- **2026-12-28, some pages of the GitHub settings ask to confirm the access** ("Confirm access", with a password, a code
  or a phone), such as the creation of the ruleset in Lab 1.6. Only the user can do it. When the user is away, fill
  the form to check its labels, create the ruleset with the API, and log the step as F2
- **2026-12-28, a real fork and a standalone copy do not behave the same.** On a fork, the checks of a commit pushed
  by MegaLinter wait for an approval (`action_required`). On a copy they do not exist. Make at least one of two walks
  on a real fork
- **2026-12-31, a headless walk needs its own learner profile too.** `agent-run.sh` used the Claude configuration of the
  maintainer: its instructions, its memory and its npm token. It now uses the profile of `vscode.ps1`
  (`megalinter-e2e-claude`), removes the variables of the calling session, denies `docker` and `podman`, and runs in
  permission mode `auto` (`E2E_PERMISSION_MODE` to change it)
- **2026-12-31, send a conditional step only when its condition is true.** A script sent step 2 of Lab 2.7 ("make
  MegaLinter commit its fixes") while the fixes were on: the agent looked for something to change, and removed the
  guard that keeps fix commits out of a failed run. Read "skip this step" before each prompt
- **2026-12-31, the approval of Labs 2.8 and 3.9 without VS Code** needs a real terminal: a pseudo terminal (`pywinpty`
  on Windows, `pty` elsewhere) works, after the agreement of the user. Read what it lists before the answer, and
  check `~/.megalinter/approved-repositories.json` after the `--revoke-repo` of the end
- **2026-12-31, the image of the flavor without a browser.** The package of an older walk refuses the push, and only the
  user can change its settings. When the user is away, rename the new flavor repository: its image gets a new package.
  Then run the audit from a copy of the course, with this name in `training-universe.json`, and log the deviation
- **2026-12-31, two labs at the same time.** From Lab 3.4, the legacy repository (Lab 3.8) can be walked while the
  labs of Patchwork go on, with one agent session for each. Lab 3.9 needs the flavor of Lab 3.6
- **2026-12-31, test a corrected prompt in a copy.** Clone the practice repository at the commit where the step starts,
  with a local bare repository as `origin`: the agent can not reach GitHub, and the walk goes on meanwhile
- **2026-12-28, answers without a prompt block are easy to forget.** The step 2 of Lab 2.4 gives its answers in a
  list, not in a block to copy. Read each step before you send its prompts
- **2026-12-28, the REST quota of GitHub (5,000 requests per hour) is shared** by every session, sub-agent and check of
  the account. `gh pr checks` and `gh pr merge` use another quota (GraphQL). Poll every 30 seconds or more

- **2027-01-02, never count on the agent to decline.** In Lab 3.4 it ran the linters with `--trust-repo-commands` by
  itself, after declining it in Lab 3.1. `agent-run.sh` now refuses the options that trust or approve a repository, and
  `--no-verify`, for Claude Code only: watch the other agents. In Labs 2.8 and 3.9, the user approves, never the agent
- **2027-01-02, from Lab 2.1 the plugin of `E2E_PLUGIN_DIR` is no longer used in Patchwork.** The agent loads the skills
  that Lab 1.5 committed, which come from `main`. To test the skills of a branch, name them in the prompt, or use the
  repositories of Level 3, which have none
- **2027-01-02, a check that passes can look at something else.** The check of Lab 3.6 passed with the name of another
  flavor. Compare what it prints with what the walk created
- **2027-01-02, never edit `agent-run.sh` while a session runs.** Bash reads the script as it goes: the end of the
  session fails, and its answer is not shown. The log is complete
- **2027-01-02, to walk Level 2 with the skills of a branch**, replace the skills committed by Lab 1.5 in
  `.claude/skills` and `.agents/skills`, after the check of this lab, in a commit of its own. Say it in the report
- **2027-01-02, an open pull request changes the answer of a repeated prompt.** To measure how often an agent asks a
  question, repeat the prompt in new repositories: in a clone of the same one, the agent finds the pull request of the
  first try and stops there
- **2027-01-02, GitHub can refuse to rename several repositories in a row** ("namespace lock could not be acquired").
  Wait 20 seconds and try again, before archiving
- **2027-01-02, `claude plugin` changes the project settings of the current folder.** Started from the MegaLinter clone,
  `vscode.ps1` emptied `enabledPlugins` and `extraKnownMarketplaces` in its `.claude/settings.json`. The script now runs
  these commands from the learner profile. At the end of a walk, check that `git status` is clean in the clone
- **2027-01-02, the trust dialog of Claude Code belongs to the user.** Ask before the walk, as the driver accepts it. Save
  the list of trusted folders first, and remove the ones of the walk at the end, with VS Code stopped (`projects` in the
  `.claude.json` of the learner profile). It is not the approval of MegaLinter, which stays refused
- **2027-01-02, a text written before a structured question can be invisible.** The panel replaces the text between two
  tool calls by a summary. The log of the session has it, the learner does not: read the screenshot, not the log
- **2027-01-02, the public pages of GitHub can be captured signed out.** Check that no sign-in banner shows
- **2027-01-02, a flavor repository with another name.** The package of an older walk keeps the name of Lab 3.6. Give the
  new name to `capture-web.mjs` of the course with `FLAVOR_REPO`, and to the check with a copy of the course, where
  `training-universe.json` has this name. The check of the course itself fails: this is not a defect of the lab
- **2027-01-02, the panel loses its scroll position between two commands of the driver.** Scroll and shoot in one command

## Known gaps to state in every report, unless you close them

- **An agent is not a beginner.** It reads past ambiguities a first-timer stops at, because it knows the
  product. Treat every sentence you had to re-read as a finding, and say that prose clarity was not
  really tested
- **The browser is driven by script**, so the GitHub pages are checked for what they show, not
  for how obvious the next click is
- **Agent output varies.** A single green walk does not prove a prompt works every time: Level 1 should
  be walked at least twice with Claude Code before a release
- **French and Spanish** are checked for structure and completeness, not walked. `labs/en/` is the
  reference and gets the walk
- Lab 1.1 installs tools that are already installed: it is read and its screenshots are checked, never
  performed
- Labs that depend on a free service quota (the Grafana and Google AI Studio free tiers)
  may be skipped when the account has none left: say so

$ARGUMENTS
