import { asciiArt } from "../../lib/ascii.js";
import Generator from "yeoman-generator";
import { execFileSync } from "child_process";
import c from "../../lib/colors.js";
import { which } from "../../lib/which.js";
import fs from "fs";
import { load as yamlLoad } from "js-yaml";

function gitOutput(args) {
  return execFileSync(which("git"), args, { encoding: "utf8" }).trim();
}

function getFirstRemoteFetchUrl() {
  const remoteNames = gitOutput(["remote"]).split(/\r?\n/).filter(Boolean);
  if (remoteNames.length === 0) {
    return "";
  }
  return gitOutput(["remote", "get-url", remoteNames[0]]);
}

export default class GeneratorMegaLinter extends Generator {
  async prompting() {
    console.log(asciiArt());
    this.log(
      c.cyan(
        `Welcome to the MegaLinter Custom Flavor generator !
When you don't know what option to select, please use default values`,
      ),
    );

    // Verify that the repo name contains "megalinter-custom-flavor"
    if (!getFirstRemoteFetchUrl().includes("megalinter-custom-flavor")) {
      throw new Error(
        "This generator must be run in a repository whose name includes 'megalinter-custom-flavor'\nExample: 'megalinter-custom-flavor-python-light'",
      );
    }
    // Fetch https://raw.githubusercontent.com/oxsecurity/megalinter/main/megalinter/descriptors/schemas/megalinter-configuration.jsonschema.json
    this.log("Fetching MegaLinter configuration schema...");
    const url =
      "https://raw.githubusercontent.com/oxsecurity/megalinter/main/megalinter/descriptors/schemas/megalinter-configuration.jsonschema.json";
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error(
        `Failed to fetch schema from ${url}: HTTP ${response.status} ${response.statusText}`,
      );
    }
    const schema = await response.json();
    const linterKeys = schema.definitions.enum_linter_keys.enum || [];
    // Documentation pages that are not named after the key of their linter
    this.linterDocPages =
      schema.definitions.enum_linter_keys["x-doc-pages"] || {};

    let defaultFlavorLabel = "MyCustomFlavor";
    let defaultSelectedLinters = [];
    if (globalThis.customFlavorLinters) {
      // Check if linters are valid , and crash if there is an invalid linter key
      globalThis.customFlavorLinters.forEach((linter) => {
        if (!linterKeys.includes(linter)) {
          throw new Error(`Invalid linter key: ${linter}`);
        }
      });
      defaultSelectedLinters = globalThis.customFlavorLinters;
    } else {
      // Initialize data from existing configuration
      const customFlavorConfigPath = this.destinationPath(
        "megalinter-custom-flavor.yml",
      );
      if (fs.existsSync(customFlavorConfigPath)) {
        const customFlavorConfigContent = fs.readFileSync(
          customFlavorConfigPath,
          "utf8",
        );
        const customFlavorConfig = yamlLoad(customFlavorConfigContent);
        if (customFlavorConfig.label) {
          defaultFlavorLabel = customFlavorConfig.label;
        }
        if (customFlavorConfig.linters) {
          defaultSelectedLinters = customFlavorConfig.linters.map((linter) =>
            linter.replace(/^\s*-\s*/, "").trim(),
          );
        }
      }
    }

    if (this.options.noPrompt === true) {
      if (defaultSelectedLinters.length === 0) {
        throw new Error(
          "--no-prompt needs --custom-flavor-linters, or an existing megalinter-custom-flavor.yml listing the linters",
        );
      }
      // Without prompts, the label is the existing one, else the end of the repository name
      const repoSuffix = getFirstRemoteFetchUrl()
        .replace(/\.git$/, "")
        .split("megalinter-custom-flavor-")[1];
      this.props = {
        customFlavorLabel:
          defaultFlavorLabel === "MyCustomFlavor" && repoSuffix
            ? repoSuffix
            : defaultFlavorLabel,
        selectedLinters: defaultSelectedLinters,
      };
      await this._computeValues();
      return;
    }

    const prompts = [
      {
        type: "input",
        name: "customFlavorLabel",
        message: "What is the label of your custom flavor?",
        default: defaultFlavorLabel,
      },
      {
        type: "checkbox",
        name: "selectedLinters",
        message:
          "Please select the linters you want to include in your custom flavor:",
        choices: linterKeys,
        default: defaultSelectedLinters,
      },
    ];

    return this.prompt(prompts).then(async (props) => {
      this.props = props;
      await this._computeValues();
    });
  }

  writing() {
    this._generateFlavorConfig();
    this._generateGitHubWorkflows();
    this._generateGitHubAction();
    this._generateReadme();
  }

  end() {
    this.log("You're all set !");
    this.log(
      c.green(
        "Now commit, push then create a GitHub Release named after the latest MegaLinter version: it publishes the latest tag used by action.yml (until then, builds only publish the beta tag)",
      ),
    );
  }

  async _computeValues() {
    // Custom flavor label
    this.customFlavorLabel = this.props.customFlavorLabel;
    // Custom flavor selected linters
    this.selectedLinters = this.props.selectedLinters
      .map((linter) => `  - ${linter}`)
      .join("\n");
    // Check at least one linter is selected
    if (this.selectedLinters.length === 0) {
      throw new Error(
        "You must select at least one linter for your custom flavor",
      );
    }
    // Markdown list: no leading indent, else markdownlint MD007 fails in the generated README
    this.selectedLintersWithLinks = this.props.selectedLinters
      .map((linter) => {
        const linterPage = this.linterDocPages[linter] || linter.toLowerCase();
        const linterUrl = `https://megalinter.io/latest/descriptors/${linterPage}/`;
        return `- [${linter}](${linterUrl})`;
      })
      .join("\n");
    // Custom flavor author is git username
    let author = "";
    try {
      author = gitOutput(["config", "user.name"]);
    } catch {
      // user.name not set in git config: leave author empty
    }
    this.customFlavorAuthor = author;
    // Get remote repo
    const remoteUrl = getFirstRemoteFetchUrl();

    // Handle both HTTPS and SSH git origins
    let repoPath, repoUrl;
    if (remoteUrl.startsWith("https://github.com/")) {
      // HTTPS format: https://github.com/user/repo.git
      repoPath = remoteUrl
        .replace("https://github.com/", "")
        .replace(".git", "");
      repoUrl = remoteUrl.replace(".git", "");
    } else if (remoteUrl.startsWith("git@github.com:")) {
      // SSH format: git@github.com:user/repo.git
      repoPath = remoteUrl.replace("git@github.com:", "").replace(".git", "");
      repoUrl = `https://github.com/${repoPath}`;
    } else {
      throw new Error(
        `Unsupported git remote format: ${remoteUrl}. Only GitHub HTTPS and SSH formats are supported.`,
      );
    }

    this.customFlavorRepo = repoPath;
    this.customFlavorRepoUrl = repoUrl;
    // Custom flavor docker image version (Docker requires lowercase repository names)
    this.customFlavorDockerImageVersion = `ghcr.io/${this.customFlavorRepo.toLowerCase()}/megalinter-custom-flavor:latest`;
  }

  _generateFlavorConfig() {
    this.fs.copyTpl(
      this.templatePath("megalinter-custom-flavor.yml"),
      this.destinationPath(`megalinter-custom-flavor.yml`),
      {
        CUSTOM_FLAVOR_LABEL: this.customFlavorLabel,
        CUSTOM_FLAVOR_LINTERS: this.selectedLinters,
      },
    );
  }

  _generateGitHubWorkflows() {
    this.fs.copyTpl(
      this.templatePath("megalinter-custom-flavor-builder.yml"),
      this.destinationPath(
        "./.github/workflows/megalinter-custom-flavor-builder.yml",
      ),
      {},
    );
    this.fs.copyTpl(
      this.templatePath("check-new-megalinter-version.yml"),
      this.destinationPath(
        "./.github/workflows/check-new-megalinter-version.yml",
      ),
      {},
    );
    this.fs.copyTpl(
      this.templatePath("zizmor.yml"),
      this.destinationPath("./.github/zizmor.yml"),
      {},
    );
  }

  _generateGitHubAction() {
    this.fs.copyTpl(
      this.templatePath("action.yml"),
      this.destinationPath("action.yml"),
      {
        CUSTOM_FLAVOR_LABEL: this.customFlavorLabel,
        CUSTOM_FLAVOR_AUTHOR: this.customFlavorAuthor,
        DOCKER_IMAGE_VERSION: this.customFlavorDockerImageVersion,
      },
    );
  }

  _generateReadme() {
    this.fs.copyTpl(
      this.templatePath("README.md"),
      this.destinationPath("README.md"),
      {
        CUSTOM_FLAVOR_LABEL: this.customFlavorLabel,
        CUSTOM_FLAVOR_LINTERS_WITH_LINKS: this.selectedLintersWithLinks,
        DOCKER_IMAGE_VERSION: this.customFlavorDockerImageVersion,
        CUSTOM_FLAVOR_GITHUB_ACTION: this.customFlavorRepo,
        CUSTOM_FLAVOR_REPO: this.customFlavorRepo,
        CUSTOM_FLAVOR_REPO_URL: this.customFlavorRepoUrl,
        CUSTOM_FLAVOR_AUTHOR: this.customFlavorAuthor,
      },
    );
  }
}
