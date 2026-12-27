# MegaLinter Custom Flavor: <%= CUSTOM_FLAVOR_LABEL %>

This custom MegaLinter aims to have an optimized Docker image size.

It is built from official MegaLinter images, but is maintained on [<%= CUSTOM_FLAVOR_REPO %>](<%= CUSTOM_FLAVOR_REPO_URL %>) by <%= CUSTOM_FLAVOR_AUTHOR %>

## Embedded linters

<%= CUSTOM_FLAVOR_LINTERS_WITH_LINKS %>

## How to use the custom flavor

Follow [MegaLinter installation guide](https://megalinter.io/latest/install-assisted/), and replace related elements in the workflow.

- **GitHub Action**: On MegaLinter step in `.github/workflows/mega-linter.yml`, define `uses: <%= CUSTOM_FLAVOR_GITHUB_ACTION %>@main`
- **Docker image**: Replace official MegaLinter image with `<%= DOCKER_IMAGE_VERSION %>`

Both use the `latest` tag, which **exists only after a release of this repository built from the latest MegaLinter version**. Before it, or to test a beta build, use the `beta` tag:

- **GitHub Action**: `uses: docker://ghcr.io/<%= CUSTOM_FLAVOR_REPO.toLowerCase() %>/megalinter-custom-flavor:beta`
- **Docker image**: `ghcr.io/<%= CUSTOM_FLAVOR_REPO.toLowerCase() %>/megalinter-custom-flavor:beta`
- **On your computer**: `npx mega-linter-runner --image ghcr.io/<%= CUSTOM_FLAVOR_REPO.toLowerCase() %>/megalinter-custom-flavor:beta`

## How the flavor is generated and updated

This custom flavor is automatically kept up to date with MegaLinter releases:

1. **Automatic version sync**: The `check-new-megalinter-version` workflow runs daily, checks for new MegaLinter releases, and automatically creates matching releases in this repository.

2. **Automated builds**: Each release triggers the `megalinter-custom-flavor-builder` workflow, which:
   - Builds a Docker image with only the selected linters
   - Publishes to GitHub Container Registry (ghcr.io)
   - Optionally publishes to Docker Hub (if credentials are configured)

3. **Available image tags**:
   - Release tags (e.g., `v9.0.0`): Built from MegaLinter releases
   - `beta` tag: Built from non-main branch pushes for testing
   - `latest` tag: Points to the most recent release built from the latest MegaLinter version, never to a `beta` build

## Configuration requirements

### Optional: Personal Access Token (use with care)

> **Security warning**: Using a Personal Access Token (PAT) is **not recommended**. Open-source projects have been heavily targeted by supply-chain attacks in recent months, and a leaked or compromised PAT can give attackers broad write access to your repository — better safe than sorry!
> If you do not need fully automatic daily version sync, you can skip the PAT entirely and trigger the `check-new-megalinter-version` workflow manually whenever you want to upgrade.

If you decide automatic daily releases are worth the trade-off, configure a `PAT_TOKEN` secret as a **repository-scoped fine-grained token** with:

- **Repository access**: Only select repositories (select this repository)
- **Repository permissions**:
  - Contents: Read and write
  - Actions: Read and write

Rotate the token regularly.

See the [Custom Flavors documentation](https://megalinter.io/beta/custom-flavors/) for detailed setup instructions.

### Optional: Docker Hub publishing

To publish to Docker Hub in addition to ghcr.io, configure:

- `DOCKERHUB_REPO` variable (e.g., your Docker Hub username)
- `DOCKERHUB_USERNAME` secret
- `DOCKERHUB_PASSWORD` secret

## How to generate the flavor manually

If you need to manually trigger a build:

1. **Create a GitHub release**: Creates a versioned build matching the tag name (e.g., `v9.0.0`)
2. **Push to any branch** (except main): Builds a `beta` tagged image for testing
3. **Manually run the workflow**: Go to Actions > Build & Push MegaLinter Custom Flavor > Run workflow

See [full Custom Flavors documentation](https://megalinter.io/beta/custom-flavors/).

## License

A MegaLinter custom flavor is still MegaLinter: this repository and the Docker image it publishes are covered by the [AGPL-3.0 license](https://github.com/oxsecurity/megalinter/blob/main/LICENSE).

The published image is built from the official MegaLinter image and bundles MegaLinter, whose source is available at [oxsecurity/megalinter](https://github.com/oxsecurity/megalinter).

[![MegaLinter is provided by OX Security](https://raw.githubusercontent.com/oxsecurity/megalinter/main/docs/assets/images/ox-banner-light.png)](https://www.ox.security/?ref=megalinter)
