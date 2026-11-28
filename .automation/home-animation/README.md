# Animation of the home page

`render.py` draws `docs/assets/images/megalinter-tour.gif`, the animation at the top of the
[home page](https://megalinter.io/latest/) and of the README. Every scene shows the output of a real
run on [oxsecurity/megalinter-demo](https://github.com/oxsecurity/megalinter-demo):

| Scene                   | Capture                                                            | Source                                                                                                          |
|-------------------------|--------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| Native mode             | `captures/native-run.txt`                                          | `npx mega-linter-runner@beta --native` on the `feature/weather-alerts` branch                                    |
| Pull request comment    | `captures/pr-comment.md`                                           | Comment of MegaLinter on [pull request #1](https://github.com/oxsecurity/megalinter-demo/pull/1)                |
| Coding agent            | `captures/agent-fix.md`, `captures/agent-fix.diff`, `captures/native-rerun.txt` | Fixes of the `fix/megalinter-errors` branch, then `npx mega-linter-runner@beta --native` on it                  |

## Refresh the captures

From a clone of `oxsecurity/megalinter-demo`:

```shell
git checkout feature/weather-alerts
npx mega-linter-runner@beta --native > native-run.log
git checkout fix/megalinter-errors
npx mega-linter-runner@beta --native > native-rerun.log
git diff feature/weather-alerts fix/megalinter-errors > agent-fix.diff
gh api repos/oxsecurity/megalinter-demo/issues/1/comments -q '.[0].body' > pr-comment.md
```

Keep in `native-run.txt` and `native-rerun.txt` the `Native mode` line, the `Linted [...]` lines,
the summary table and the final result line of each log, with their colors.

## Render

Needs Microsoft Edge or Google Chrome, and the Python dev requirements (`pillow`, `markdown`):

```shell
python .automation/home-animation/render.py
```

`scene.html` shows one frame per `?frame=<index>` URL, computed by `scene.js` from the captures:
`render.py` takes a screenshot of each frame with the browser in headless mode, then encodes the GIF
with one palette for all the frames. It fails if the GIF is larger than 2 MB.
