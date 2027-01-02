import assert from "assert";
import { spawnSync } from "child_process";
import fs from "fs";
import os from "os";
import path from "path";
import { MegaLinterRunner } from "../lib/index.js";
import { safePathEnvironment, which } from "../lib/which.js";

const isWindows = process.platform === "win32";
const executable = (name) => (isWindows ? `${name}.exe` : name);

describe("Programs started by the runner", () => {
  const previousPath = process.env.PATH;
  const previousFolder = process.cwd();
  let root;
  let repository;

  function addProgram(folder, name = "docker") {
    fs.mkdirSync(folder, { recursive: true });
    const file = path.join(folder, executable(name));
    fs.writeFileSync(file, "", { mode: 0o755 });
    return file;
  }

  function setPath(...folders) {
    process.env.PATH = folders.join(path.delimiter);
  }

  beforeEach(() => {
    root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "ml-which-")));
    repository = path.join(root, "repository");
    addProgram(repository);
    process.chdir(repository);
  });

  afterEach(() => {
    process.chdir(previousFolder);
    process.env.PATH = previousPath;
    fs.rmSync(root, { recursive: true, force: true });
  });

  it("are not searched in the current folder", () => {
    const installed = addProgram(path.join(root, "bin"));
    setPath("", ".", "tools", path.join(root, "bin"));
    addProgram(path.join(repository, "tools"));
    assert.strictEqual(which("docker"), installed);
    setPath("", ".", "tools");
    assert.throws(() => which("docker"), /Command not found in PATH: docker/);
  });

  it("are not searched in the node_modules added by npx", () => {
    const folder = path.join(repository, "node_modules", ".bin");
    addProgram(folder);
    setPath(folder);
    assert.throws(() => which("docker"), /Command not found in PATH/);
  });

  it("are used from the repository only when there is no other", () => {
    const inside = addProgram(path.join(repository, ".venv", "bin"), "uv");
    setPath(path.dirname(inside), path.join(root, "bin"));
    // Activated virtual environment: the user has chosen it
    assert.strictEqual(which("uv"), inside);
    const outside = addProgram(path.join(root, "bin"), "uv");
    assert.strictEqual(which("uv"), outside);
    // Same with --path
    process.chdir(root);
    fs.mkdirSync(path.join(root, "elsewhere"));
    process.chdir(path.join(root, "elsewhere"));
    assert.strictEqual(which("uv"), inside);
    assert.strictEqual(which("uv", repository), outside);
  });

  it("are found in the home folder when the runner is started from it", () => {
    const homeVariable = isWindows ? "USERPROFILE" : "HOME";
    const previousHome = process.env[homeVariable];
    process.env[homeVariable] = repository;
    try {
      const inside = addProgram(path.join(repository, ".local", "bin"), "uv");
      const outside = addProgram(path.join(root, "bin"), "uv");
      setPath(path.dirname(inside), path.dirname(outside));
      assert.strictEqual(which("uv"), inside);
    } finally {
      process.env[homeVariable] = previousHome;
    }
  });

  it("are files that can be started without a shell", () => {
    const shims = path.join(root, "shims");
    fs.mkdirSync(path.join(shims, isWindows ? "unused" : "docker"), {
      recursive: true,
    });
    fs.writeFileSync(path.join(shims, isWindows ? "docker.cmd" : "other"), "");
    const installed = addProgram(path.join(root, "bin"));
    setPath(shims, path.dirname(installed));
    assert.strictEqual(which("docker"), installed);
  });

  it("only search other programs in the folders of PATH outside of the repository", () => {
    const bin = path.join(root, "bin");
    setPath(path.join(repository, "node_modules", ".bin"), ".", "", bin);
    const env = safePathEnvironment();
    const names = Object.keys(env).filter((name) =>
      isWindows ? name.toUpperCase() === "PATH" : name === "PATH",
    );
    assert.strictEqual(names.length, 1);
    assert.strictEqual(env[names[0]], bin);
  });

  it("run the container engine by its absolute path", async () => {
    const installed = addProgram(path.join(root, "bin"));
    setPath(repository, path.dirname(installed));
    const runner = new MegaLinterRunner();
    const started = [];
    runner.spawnSyncFn = (command) => {
      started.push(command);
      return { status: 0 };
    };
    await runner.run({ image: "megalinter-test:fake", nodockerpull: true });
    assert.deepStrictEqual(started, [installed]);
  });

  it("do not include a container engine that is only in the current folder", async () => {
    setPath(path.join(root, "bin"));
    const runner = new MegaLinterRunner();
    runner.spawnSyncFn = () => assert.fail("nothing must be started");
    const result = await runner.run({ image: "megalinter-test:fake" });
    assert.strictEqual(result.status, 1);
    assert.match(result.errorMsg, /docker has not been found/);
  });

  it("can be started from a folder with spaces", () => {
    const folder = path.join(root, "Program Files");
    fs.mkdirSync(folder);
    if (isWindows) {
      fs.copyFileSync(process.execPath, path.join(folder, "node.exe"));
    } else {
      fs.symlinkSync(process.execPath, path.join(folder, "node"));
    }
    setPath(folder);
    const result = spawnSync(which("node"), ["-p", "'started'"], {
      encoding: "utf8",
      windowsHide: true,
    });
    assert.strictEqual(result.stdout.trim(), "started");
  });
});
