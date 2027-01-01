import assert from "assert";
import { createEnv } from "yeoman-environment";
import { TestAdapter } from "@yeoman/adapter/testing";
import * as path from "path";
import os from "os";
import fs from "fs";
import { load as yamlLoad } from "js-yaml";
import { fileURLToPath } from "url";
import { dirname } from "path";

import { DEFAULT_RELEASE } from "../lib/config.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const GENERATOR_PATH = path.resolve(
  path.join(__dirname, "..", "generators", "mega-linter"),
);

const DEFAULT_ANSWERS = {
  flavor: "all",
  ci: "gitHubActions",
  copyPaste: false,
  spellingMistakes: false,
  version: DEFAULT_RELEASE,
  defaultBranch: "main",
  validateAllCodeBase: "all",
  applyFixes: false,
  ox: false,
};

async function runGenerator(answers, generatorOptions = undefined) {
  const originalCwd = process.cwd();
  const tmpDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "ml-gen-"));
  const adapter = new TestAdapter({
    mockedAnswers: { ...DEFAULT_ANSWERS, ...answers },
  });
  try {
    process.chdir(tmpDir);
    const env = createEnv({ adapter, cwd: tmpDir });
    await env.run([GENERATOR_PATH], generatorOptions);
    return tmpDir;
  } finally {
    process.chdir(originalCwd);
  }
}

describe("Install generator (--install)", function () {
  this.timeout(30000);

  it("generates GitHub Actions workflow and .mega-linter.yml for default options", async () => {
    const tmpDir = await runGenerator({});
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".mega-linter.yml")),
      ".mega-linter.yml should be created",
    );
    assert.ok(
      fs.existsSync(
        path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      ),
      ".github/workflows/mega-linter.yml should be created",
    );
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".gitignore")),
      ".gitignore should be created",
    );
    const gitignore = await fs.promises.readFile(
      path.join(tmpDir, ".gitignore"),
      "utf8",
    );
    assert.match(gitignore, /megalinter-reports\//);
  });

  // The workflow published in TEMPLATES and in the documentation is the installer output
  it("matches the published workflow samples", async () => {
    const tmpDir = await runGenerator({
      applyFixes: true,
      validateAllCodeBase: "diff",
      copyPaste: true,
      spellingMistakes: true,
    });
    const workflow = fs.readFileSync(
      path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      "utf8",
    );
    const repo = path.join(__dirname, "..", "..");
    const templatePath = path.join(repo, "TEMPLATES", "mega-linter.yml");
    const docPath = path.join(repo, "docs", "install-github.md");
    const read = (file) => fs.readFileSync(file, "utf8").replace(/\r\n/g, "\n");
    const doc = read(docPath);
    const block =
      /(<!-- install-github-workflow-start -->\n\n```yml\n)[\s\S]*?(```\n\n<!-- install-github-workflow-end -->)/;
    assert.match(doc, block, `markers not found in ${docPath}`);
    const newDoc = doc.replace(
      block,
      (match, start, end) => start + workflow + end,
    );

    if (process.env.npm_lifecycle_event === "update-samples") {
      fs.writeFileSync(templatePath, workflow);
      fs.writeFileSync(docPath, newDoc);
      return;
    }
    const help = "outdated: run `npm run update-samples` in mega-linter-runner";
    assert.strictEqual(read(templatePath), workflow, `${templatePath} ${help}`);
    assert.strictEqual(doc, newDoc, `${docPath} ${help}`);
  });

  it("handles a default branch other than main and master", async () => {
    const readWorkflow = async (defaultBranch) => {
      const tmpDir = await runGenerator(
        {},
        {
          noPrompt: true,
          promptAnswers: { defaultBranch, validateAllCodeBase: "diff" },
        },
      );
      return yamlLoad(
        fs.readFileSync(
          path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
          "utf8",
        ),
      );
    };
    // Unquoted, YAML would read 8.0 as a number
    let workflow;
    for (const branch of ["8.0", "develop"]) {
      workflow = await readWorkflow(branch);
      assert.deepStrictEqual(workflow.on.pull_request.branches, [
        "main",
        "master",
        branch,
      ]);
    }
    const step = workflow.jobs.megalinter.steps.find((s) => s.id === "ml");
    assert.match(
      step.env.VALIDATE_ALL_CODEBASE,
      /format\('refs\/heads\/\{0\}', github\.event\.repository\.default_branch\)/,
    );
    assert.deepStrictEqual(
      (await readWorkflow("main")).on.pull_request.branches,
      ["main", "master"],
    );
  });

  it("pins the third-party actions of the GitHub Actions workflow to a commit SHA", async () => {
    const tmpDir = await runGenerator({});
    const workflow = await fs.promises.readFile(
      path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      "utf8",
    );
    const uses = [...workflow.matchAll(/^\s+uses: (.+)$/gm)].map(
      (match) => match[1],
    );
    const megalinter = uses.filter((ref) => ref.startsWith("oxsecurity/"));
    // MegaLinter itself follows the version chosen by the user
    assert.deepStrictEqual(megalinter, [
      `oxsecurity/megalinter@${DEFAULT_RELEASE} # zizmor: ignore[unpinned-uses]`,
    ]);
    const thirdParty = uses.filter((ref) => !megalinter.includes(ref));
    assert.ok(thirdParty.length > 0, "third-party actions should be found");
    for (const ref of thirdParty) {
      assert.match(ref, /^[^@]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$/);
    }
  });

  it("never pushes the fixes directly to the default branch", async () => {
    const tmpDir = await runGenerator({ applyFixes: true });
    const workflow = yamlLoad(
      fs.readFileSync(
        path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
        "utf8",
      ),
    );
    const commitSteps = Object.values(workflow.jobs)
      .flatMap((job) => job.steps)
      .filter((step) =>
        String(step.if).includes("env.APPLY_FIXES_MODE == 'commit'"),
      );
    assert.strictEqual(commitSteps.length, 2);
    for (const step of commitSteps) {
      assert.match(
        step.if.replace(/\s+/g, " "),
        /!contains\( fromJSON\(format\('\["main", "master", "\{0\}"\]', github\.event\.repository\.default_branch\)\), github\.head_ref \|\| github\.ref_name \) &&/,
        step.name,
      );
    }
  });

  it("indents the DISABLE entries of .mega-linter.yml only when DISABLE is active", async () => {
    const readConfig = async (answers) =>
      fs.promises.readFile(
        path.join(await runGenerator(answers), ".mega-linter.yml"),
        "utf8",
      );
    const nothingDisabled = await readConfig({
      copyPaste: true,
      spellingMistakes: true,
    });
    assert.match(nothingDisabled, /^# DISABLE:\n# - COPYPASTE .*\n# - SPELL /m);
    const spellDisabled = await readConfig({
      copyPaste: true,
      spellingMistakes: false,
    });
    assert.match(
      spellDisabled,
      /^DISABLE:\n {2}# - COPYPASTE .*\n {2}- SPELL /m,
    );
  });

  it("generates GitLab CI config when ci=gitLabCI", async () => {
    const tmpDir = await runGenerator({ ci: "gitLabCI" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".gitlab-ci.yml")),
      ".gitlab-ci.yml should be created",
    );
    assert.ok(
      !fs.existsSync(
        path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      ),
      "GitHub Actions workflow should NOT be created",
    );
  });

  it("generates Azure Pipelines config when ci=azure", async () => {
    const tmpDir = await runGenerator({ ci: "azure" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, "azure-pipelines.yml")),
      "azure-pipelines.yml should be created",
    );
  });

  it("generates Jenkinsfile when ci=jenkins", async () => {
    const tmpDir = await runGenerator({ ci: "jenkins" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, "Jenkinsfile")),
      "Jenkinsfile should be created",
    );
  });

  it("generates Bitbucket Pipelines config when ci=bitbucket", async () => {
    const tmpDir = await runGenerator({ ci: "bitbucket" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, "bitbucket-pipelines.yml")),
      "bitbucket-pipelines.yml should be created",
    );
  });

  it("generates Drone CI config when ci=droneCI", async () => {
    const tmpDir = await runGenerator({ ci: "droneCI" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".drone.yml")),
      ".drone.yml should be created",
    );
  });

  it("generates Concourse CI config when ci=concourse", async () => {
    const tmpDir = await runGenerator({ ci: "concourse" });
    assert.ok(
      fs.existsSync(path.join(tmpDir, "concourse-task.yml")),
      "concourse-task.yml should be created",
    );
  });

  it("uses python flavor in generated GitHub Actions workflow", async () => {
    const tmpDir = await runGenerator({ flavor: "python" });
    const workflow = await fs.promises.readFile(
      path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      "utf8",
    );
    assert.match(workflow, /megalinter\/flavors\/python/);
  });

  it("generates .cspell.json when spellingMistakes is true", async () => {
    const tmpDir = await runGenerator({ spellingMistakes: true });
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".cspell.json")),
      ".cspell.json should be created",
    );
  });

  it("does not generate .cspell.json when spellingMistakes is false", async () => {
    const tmpDir = await runGenerator({ spellingMistakes: false });
    assert.ok(
      !fs.existsSync(path.join(tmpDir, ".cspell.json")),
      ".cspell.json should NOT be created",
    );
  });

  it("generates .jscpd.json when copyPaste is true", async () => {
    const tmpDir = await runGenerator({ copyPaste: true });
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".jscpd.json")),
      ".jscpd.json should be created",
    );
  });

  it("does not generate .jscpd.json when copyPaste is false", async () => {
    const tmpDir = await runGenerator({ copyPaste: false });
    assert.ok(
      !fs.existsSync(path.join(tmpDir, ".jscpd.json")),
      ".jscpd.json should NOT be created",
    );
  });

  it("reflects applyFixes=true in the generated workflow", async () => {
    const tmpDir = await runGenerator({ applyFixes: true });
    const workflow = await fs.promises.readFile(
      path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      "utf8",
    );
    assert.match(workflow, /APPLY_FIXES:\s*all/);
  });

  it("reflects applyFixes=false in the generated workflow", async () => {
    const tmpDir = await runGenerator({ applyFixes: false });
    const workflow = await fs.promises.readFile(
      path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      "utf8",
    );
    assert.match(workflow, /APPLY_FIXES:\s*none/);
  });

  it("writes MEGALINTER_FLAVOR and MEGALINTER_VERSION in .mega-linter.yml", async () => {
    const tmpDir = await runGenerator({ flavor: "python" });
    const config = await fs.promises.readFile(
      path.join(tmpDir, ".mega-linter.yml"),
      "utf8",
    );
    assert.match(config, /MEGALINTER_FLAVOR: python/);
    assert.match(config, new RegExp(`MEGALINTER_VERSION: ${DEFAULT_RELEASE}`));
  });

  it("runs fully non-interactively with noPrompt and CLI answers", async () => {
    const failingAdapterAnswers = {};
    const tmpDir = await runGenerator(failingAdapterAnswers, {
      noPrompt: true,
      promptAnswers: { flavor: "python", ci: "gitLabCI", applyFixes: true },
    });
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".gitlab-ci.yml")),
      ".gitlab-ci.yml should be created",
    );
    const config = await fs.promises.readFile(
      path.join(tmpDir, ".mega-linter.yml"),
      "utf8",
    );
    assert.match(config, /MEGALINTER_FLAVOR: python/);
    assert.match(config, /APPLY_FIXES: all/);
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".cspell.json")),
      ".cspell.json created from non-interactive defaults",
    );
  });

  it("only prompts for unanswered questions when promptAnswers is partial", async () => {
    const tmpDir = await runGenerator(
      { spellingMistakes: false, copyPaste: false },
      { promptAnswers: { ci: "azure", flavor: "documentation" } },
    );
    assert.ok(
      fs.existsSync(path.join(tmpDir, "azure-pipelines.yml")),
      "azure-pipelines.yml should be created from CLI answer",
    );
    const config = await fs.promises.readFile(
      path.join(tmpDir, ".mega-linter.yml"),
      "utf8",
    );
    assert.match(config, /MEGALINTER_FLAVOR: documentation/);
  });

  it("writes only manual instructions when ci=other", async () => {
    const tmpDir = await runGenerator({ ci: "other" });
    assert.ok(
      !fs.existsSync(
        path.join(tmpDir, ".github", "workflows", "mega-linter.yml"),
      ),
      "no GitHub workflow when ci=other",
    );
    assert.ok(
      !fs.existsSync(path.join(tmpDir, ".gitlab-ci.yml")),
      "no GitLab CI when ci=other",
    );
    assert.ok(
      fs.existsSync(path.join(tmpDir, ".mega-linter.yml")),
      ".mega-linter.yml is still created when ci=other",
    );
  });

  it("links only existing pages of the documentation", async () => {
    const generatorsDir = path.join(__dirname, "..", "generators");
    const docsDir = path.join(__dirname, "..", "..", "docs");
    const files = await fs.promises.readdir(generatorsDir, {
      recursive: true,
      withFileTypes: true,
    });
    for (const file of files.filter((entry) => entry.isFile())) {
      const filePath = path.join(file.parentPath, file.name);
      const content = await fs.promises.readFile(filePath, "utf8");
      // The links built with a variable (${...}) are not checked
      for (const [link, page] of content.matchAll(
        /https:\/\/megalinter\.io\/([\w./-]+)(?![\w./-]*\$)/g,
      )) {
        const [version, ...pagePath] = page.replace(/\/$/, "").split("/");
        assert.ok(
          ["latest", "beta"].includes(version) &&
            fs.existsSync(path.join(docsDir, `${pagePath.join("/")}.md`)),
          `${link} in ${file.name}: no such page`,
        );
      }
    }
  });
});
