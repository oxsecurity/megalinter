# Banner of the home page

`render_banner.py` draws `docs/assets/images/megalinter-banner.png`, the banner at the top of the
[home page](https://megalinter.io/latest/), from `banner.html`:

| File              | Content                                                                   |
|-------------------|---------------------------------------------------------------------------|
| `banner.html`     | Layout and texts, with the Satoshi font of the documentation              |
| `art.png`         | The illustration on the right (MegaLinter bull, llama and language icons) |
| `ox-wordmark.png` | The OX Security wordmark                                                  |

The figures are read from the files that `.automation/build.py` keeps up to date, so render the
banner again after a release to refresh them:

| Figure                | Source                                                                      |
|-----------------------|-----------------------------------------------------------------------------|
| Major version (`v10`) | `version` of `mega-linter-runner/package.json`                              |
| Number of linters     | `**N linters**` in `docs/index.md`                                          |
| Downloads             | `DOCKER_PULLS_BADGE` of `.automation/build.py`, rounded down to the million |
| Repositories          | `Used by` badge of `docs/used-by-stats.md`, rounded down to the hundred     |

## Render

Needs Microsoft Edge or Google Chrome:

```shell
python .automation/home-banner/render_banner.py
```

Pass `--browser <path>` when the browser is not found.
