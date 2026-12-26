# Banners of the pull request comments

`render_banners.py` draws the banners that MegaLinter shows at the bottom of pull request comments
and job summaries:

| Source                 | Image in `docs/assets/images/` | Shown by                 |
|------------------------|--------------------------------|--------------------------|
| `ox-banner-light.html` | `ox-banner-light.png`          | MegaLinter v11 and later |

MegaLinter v8.4 to v10 load `ox-banner.png` from the `main` branch, so changing that file changes
the comments of the versions already released.

## Render

Needs Microsoft Edge or Google Chrome:

```shell
python .automation/comment-banners/render_banners.py
```

Pass `--browser <path>` when the browser is not found.
