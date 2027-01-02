import assert from "assert";
import { createEnv } from "yeoman-environment";
import { TestAdapter } from "@yeoman/adapter/testing";
import * as path from "path";
import os from "os";
import fs from "fs";
import { execSync } from "child_process";
import { fileURLToPath } from "url";
import { dirname } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const GENERATOR_PATH = path.resolve(
  path.join(__dirname, "..", "generators", "mega-linter-custom-flavor"),
);

async function makeGitRepo(remoteUrl) {
  const tmpDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "ml-cf-"));
  execSync("git init", { cwd: tmpDir });
  execSync(`git remote add origin ${remoteUrl}`, { cwd: tmpDir });
  execSync("git config user.email test@example.com", { cwd: tmpDir });
  execSync("git config user.name test-user", { cwd: tmpDir });
  return tmpDir;
}

async function runGenerator(tmpDir, mockedAnswers, options = {}) {
  const originalCwd = process.cwd();
  const adapter = new TestAdapter({ mockedAnswers });
  try {
    process.chdir(tmpDir);
    const env = createEnv({ adapter, cwd: tmpDir });
    await env.run([GENERATOR_PATH], options);
  } finally {
    process.chdir(originalCwd);
  }
}

describe("Custom flavor generator (--custom-flavor-setup)", function () {
  this.timeout(30000);

  it("throws when run in a repo whose name does not include 'megalinter-custom-flavor'", async () => {
    const tmpDir = await makeGitRepo(
      "https://github.com/example/some-other-repo.git",
    );
    await assert.rejects(
      runGenerator(tmpDir, {}),
      /megalinter-custom-flavor/,
      "should reject when remote URL lacks 'megalinter-custom-flavor'",
    );
  });

  describe("when run in a properly named repo with mocked schema fetch", function () {
    const originalFetch = globalThis.fetch;

    beforeEach(() => {
      const fakeSchema = {
        definitions: {
          enum_linter_keys: {
            enum: [
              "YAML_PRETTIER",
              "YAML_YAMLLINT",
              "PYTHON_RUFF",
              "JAVASCRIPT_ES",
            ],
            "x-doc-pages": { JAVASCRIPT_ES: "javascript_eslint" },
          },
        },
      };
      globalThis.fetch = async () => ({
        ok: true,
        json: async () => fakeSchema,
      });
    });

    afterEach(() => {
      globalThis.fetch = originalFetch;
      delete globalThis.customFlavorLinters;
    });

    it("generates expected files for a HTTPS remote", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-yaml.git",
      );
      await runGenerator(tmpDir, {
        customFlavorLabel: "MyYamlFlavor",
        selectedLinters: ["YAML_PRETTIER", "YAML_YAMLLINT"],
      });
      assert.ok(
        fs.existsSync(path.join(tmpDir, "megalinter-custom-flavor.yml")),
        "megalinter-custom-flavor.yml should be created",
      );
      assert.ok(
        fs.existsSync(path.join(tmpDir, "action.yml")),
        "action.yml should be created",
      );
      assert.ok(
        fs.existsSync(path.join(tmpDir, "README.md")),
        "README.md should be created",
      );
      assert.ok(
        fs.existsSync(
          path.join(
            tmpDir,
            ".github",
            "workflows",
            "megalinter-custom-flavor-builder.yml",
          ),
        ),
        "builder workflow should be created",
      );
      const flavorYml = await fs.promises.readFile(
        path.join(tmpDir, "megalinter-custom-flavor.yml"),
        "utf8",
      );
      assert.match(flavorYml, /MyYamlFlavor/);
      assert.match(flavorYml, /YAML_PRETTIER/);
      assert.match(flavorYml, /YAML_YAMLLINT/);
    });

    it("downloads the schema from oxsecurity and shows the HTTP status of a failure", async () => {
      const urls = [];
      globalThis.fetch = async (url) => {
        urls.push(url);
        return { ok: false, status: 429, statusText: "Too Many Requests" };
      };
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-yaml.git",
      );
      await assert.rejects(
        runGenerator(tmpDir, {}),
        /HTTP 429 Too Many Requests/,
      );
      assert.strictEqual(urls.length, 1);
      assert.match(
        urls[0],
        /^https:\/\/raw\.githubusercontent\.com\/oxsecurity\/megalinter\/main\//,
      );
    });

    it("supports SSH-form git remotes", async () => {
      const tmpDir = await makeGitRepo(
        "git@github.com:example/megalinter-custom-flavor-python.git",
      );
      await runGenerator(tmpDir, {
        customFlavorLabel: "MyPythonFlavor",
        selectedLinters: ["PYTHON_RUFF"],
      });
      const readme = await fs.promises.readFile(
        path.join(tmpDir, "README.md"),
        "utf8",
      );
      assert.match(readme, /MyPythonFlavor/);
      assert.match(
        readme,
        /https:\/\/github\.com\/example\/megalinter-custom-flavor-python/,
      );
    });

    it("asks nothing with noPrompt: linters from --custom-flavor-linters, label from the repository name", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-patchwork.git",
      );
      globalThis.customFlavorLinters = ["PYTHON_RUFF", "YAML_YAMLLINT"];
      // A prompt would answer the default label, MyCustomFlavor
      await runGenerator(tmpDir, {}, { noPrompt: true, force: true });
      const flavorYml = await fs.promises.readFile(
        path.join(tmpDir, "megalinter-custom-flavor.yml"),
        "utf8",
      );
      assert.match(flavorYml, /label: patchwork/);
      assert.match(flavorYml, /PYTHON_RUFF/);
      assert.match(flavorYml, /YAML_YAMLLINT/);
    });

    it("links each linter to its documentation page, even when it is not named after its key", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-links.git",
      );
      await runGenerator(tmpDir, {
        customFlavorLabel: "Links",
        selectedLinters: ["JAVASCRIPT_ES", "PYTHON_RUFF"],
      });
      const readme = await fs.promises.readFile(
        path.join(tmpDir, "README.md"),
        "utf8",
      );
      assert.match(
        readme,
        /\[JAVASCRIPT_ES\]\(https:\/\/megalinter\.io\/latest\/descriptors\/javascript_eslint\/\)/,
      );
      assert.match(
        readme,
        /\[PYTHON_RUFF\]\(https:\/\/megalinter\.io\/latest\/descriptors\/python_ruff\/\)/,
      );
    });

    it("rejects noPrompt without any linter", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-empty.git",
      );
      await assert.rejects(
        runGenerator(tmpDir, {}, { noPrompt: true }),
        /--no-prompt needs --custom-flavor-linters/,
      );
    });

    it("rejects an invalid linter key when seeded via globalThis.customFlavorLinters", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-bad.git",
      );
      globalThis.customFlavorLinters = ["YAML_PRETTIER", "NOT_A_REAL_LINTER"];
      await assert.rejects(
        runGenerator(tmpDir, {}),
        /Invalid linter key: NOT_A_REAL_LINTER/,
      );
    });

    it("uses seeded linters from globalThis.customFlavorLinters when valid", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/example/megalinter-custom-flavor-seeded.git",
      );
      globalThis.customFlavorLinters = ["YAML_PRETTIER"];
      await runGenerator(tmpDir, {
        customFlavorLabel: "SeededFlavor",
        selectedLinters: ["YAML_PRETTIER"],
      });
      const flavorYml = await fs.promises.readFile(
        path.join(tmpDir, "megalinter-custom-flavor.yml"),
        "utf8",
      );
      assert.match(flavorYml, /YAML_PRETTIER/);
    });

    it("lowercases owner and repository name in Docker image URL for action.yml and README.md", async () => {
      const tmpDir = await makeGitRepo(
        "https://github.com/My-Org/megalinter-custom-flavor-Demo.git",
      );
      await runGenerator(tmpDir, {
        customFlavorLabel: "DemoFlavor",
        selectedLinters: ["YAML_PRETTIER"],
      });
      const actionYml = await fs.promises.readFile(
        path.join(tmpDir, "action.yml"),
        "utf8",
      );
      const readme = await fs.promises.readFile(
        path.join(tmpDir, "README.md"),
        "utf8",
      );
      assert.match(
        actionYml,
        /docker:\/\/ghcr\.io\/my-org\/megalinter-custom-flavor-demo\/megalinter-custom-flavor:latest/,
      );
      assert.match(
        readme,
        /ghcr\.io\/my-org\/megalinter-custom-flavor-demo\/megalinter-custom-flavor:latest/,
      );
    });
  });
});
