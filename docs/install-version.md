---
title: Selecting a MegaLinter version to use
description: You can use latest release or beta version of MegaLinter, know the differences !
---
<!-- markdownlint-disable MD013 -->

# Which version to use ?

<!-- # MAJOR-RELEASE-IMPACTED -->

> **Docker registry change (since v9.5.0)**: MegaLinter Docker images are **published only to GitHub Container Registry (`ghcr.io`)**. The Docker Hub registry (`docker.io/oxsecurity/megalinter`, formerly `oxsecurity/megalinter:*`) is **frozen at v9.4.0** until we implement OIDC-based publishing to Docker Hub.
> Docker Hub does not have v10 images: if you pull `oxsecurity/megalinter` from Docker Hub you will stay on v9.4.0. To get v10, switch your `image:` / `docker pull` references to `ghcr.io/oxsecurity/megalinter:v10` (same applies to `:beta` and all [flavor](flavors.md) tags like `ghcr.io/oxsecurity/megalinter-python:v10`).
> GitHub Action users (`uses: oxsecurity/megalinter@v10`) are not affected, as the action already pulls from `ghcr.io`.

The following instructions examples are using latest MegaLinter stable version (**v10** , always corresponding to the [latest release](https://github.com/oxsecurity/megalinter/releases))

- Docker image: `ghcr.io/oxsecurity/megalinter:v10`
- GitHub Action: `oxsecurity/megalinter@v10`

You can also use **beta** version (corresponding to the content of main branch)

- Docker image: `ghcr.io/oxsecurity/megalinter:beta`
- GitHub Action: `oxsecurity/megalinter@beta`


