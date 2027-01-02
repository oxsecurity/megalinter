// cspell:ignore packagetype bdist (PyPI JSON API fields)
// cspell:ignore PYTHONUTF
import assert from "assert";
import crypto from "crypto";
import fs from "fs";
import os from "os";
import path from "path";
import { spawnSync } from "child_process";
import { NativeRunner, storesAlwaysApproval } from "../lib/native.js";
import { optionsDefinition } from "../lib/options.js";

function jsonResponse(body) {
  return { ok: true, status: 200, json: async () => body };
}

function binaryResponse(buffer) {
  return {
    ok: true,
    status: 200,
    arrayBuffer: async () =>
      buffer.buffer.slice(
        buffer.byteOffset,
        buffer.byteOffset + buffer.byteLength,
      ),
  };
}

function project(releases) {
  const result = {};
  for (const [version, uploaded] of Object.entries(releases)) {
    result[version] = [{ upload_time_iso_8601: uploaded }];
  }
  return { releases: result };
}

function makeRunner(fetchFn, extra = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "ml-native-"));
  return new NativeRunner({ fetchFn, home, ...extra });
}

describe("mega-linter-runner native mode", () => {
  describe("options", () => {
    it("rejects Docker-only options", () => {
      const runner = makeRunner(async () => {});
      for (const options of [
        { image: "x" },
        { platform: "linux/amd64" },
        { containerName: "x" },
        { nodockerpull: true },
        { flavor: "python" },
        { containerEngine: "podman" },
        // Values given by the command line for --no-remove-container and --no-user-map
        { removeContainer: false },
        { userMap: false },
      ]) {
        assert.throws(() => runner.assertSupportedOptions(options), /Docker/);
      }
    });

    it("does not silently drop --trust-repo-commands with --native-setup", () => {
      const runner = makeRunner(async () => {});
      assert.throws(
        () =>
          runner.assertSupportedOptions({
            nativeSetup: true,
            trustRepoCommands: true,
          }),
        /--native --trust-repo-commands/,
      );
      runner.assertSupportedOptions({ trustRepoCommands: true });
    });

    // Options as parsed from the command line, with their defaults: a Docker-only option with a
    // default value would make every native command fail
    it("accepts the parsed options of a native command", () => {
      const runner = makeRunner(async () => {});
      for (const args of [
        ["--native", "--release", "beta"],
        ["--install-linters", "--release", "beta"],
        ["--native", "--fix", "--filesonly", "src/app.py"],
        ["--doctor"],
        ["--check-plugin", "a.megalinter-descriptor.yml", "--json"],
        ["--list-linters", "--json"],
        ["--prune-cache"],
        ["--uninstall-linters", "PYTHON_BLACK"],
      ]) {
        const options = optionsDefinition.parse([
          "node",
          "mega-linter-runner",
          ...args,
        ]);
        assert.doesNotThrow(() => runner.assertSupportedOptions(options));
      }
      const docker = optionsDefinition.parse([
        "node",
        "mega-linter-runner",
        "--native",
        "--platform",
        "linux/arm64",
      ]);
      assert.throws(() => runner.assertSupportedOptions(docker), /--platform/);
    });

    it("refuses Intel Macs, not Apple Silicon under Rosetta", () => {
      const sysctl = (answer) => () => ({ status: 0, stdout: answer });
      const intel = makeRunner(async () => {}, {
        platform: "darwin",
        arch: "x64",
        spawnSyncFn: () => ({ status: 1, stdout: "" }),
      });
      assert.throws(() => intel.assertSupportedPlatform(), /Intel Macs/);
      const rosetta = makeRunner(async () => {}, {
        platform: "darwin",
        arch: "x64",
        spawnSyncFn: sysctl("1\n"),
      });
      assert.doesNotThrow(() => rosetta.assertSupportedPlatform());
      for (const [platform, arch] of [
        ["darwin", "arm64"],
        ["linux", "x64"],
        ["win32", "x64"],
      ]) {
        const runner = makeRunner(async () => {}, {
          platform,
          arch,
          spawnSyncFn: () => {
            throw new Error("sysctl is only asked on Intel macOS");
          },
        });
        assert.doesNotThrow(() => runner.assertSupportedPlatform());
      }
    });

    it("rejects an unknown runtime policy", () => {
      const runner = makeRunner(async () => {});
      assert.throws(
        () => runner.assertSupportedOptions({ runtimes: "sometimes" }),
        /--runtimes/,
      );
    });

    it("builds the run command", () => {
      const runner = makeRunner(async () => {});
      const args = runner.buildArguments({ path: "/work", runtimes: "auto" });
      assert.deepStrictEqual(args, [
        "run",
        "--input",
        path.resolve("/work"),
        "--runtimes",
        "auto",
      ]);
    });

    it("builds the install-linters command with linter keys and --all", () => {
      const runner = makeRunner(async () => {});
      const args = runner.buildArguments({
        installLinters: true,
        _: ["PYTHON_BLACK", "JAVASCRIPT_ES"],
        all: true,
        path: "/work",
      });
      assert.deepStrictEqual(args.slice(0, 4), [
        "install-linters",
        "PYTHON_BLACK",
        "JAVASCRIPT_ES",
        "--all",
      ]);
    });

    it("never trusts the repository unless asked", () => {
      const runner = makeRunner(async () => {});
      assert.ok(!runner.buildArguments({}).includes("--trust-repo-commands"));
      assert.ok(
        runner
          .buildArguments({ trustRepoCommands: true })
          .includes("--trust-repo-commands"),
      );
    });

    describe("--always-approve-repo", () => {
      const parse = (...args) =>
        optionsDefinition.parse([
          "node",
          "mega-linter-runner",
          "--always-approve-repo",
          ...args,
        ]);
      const input = ["--input", path.resolve("/work")];

      it("is stored when it is used alone", () => {
        const runner = makeRunner(async () => {});
        for (const args of [[], ["--release", "beta"], ["--debug"]]) {
          const options = parse("--path", "/work", ...args);
          assert.ok(storesAlwaysApproval(options));
          runner.assertSupportedOptions(options);
          assert.deepStrictEqual(runner.buildArguments(options), [
            "always-approve-repo",
            ...input,
          ]);
        }
        assert.ok(!storesAlwaysApproval({}));
      });

      it("applies to one run with --native", () => {
        const runner = makeRunner(async () => {});
        for (const [args, command] of [
          [[], "run"],
          [["--fix", "--json"], "run"],
          [["--prerun"], "prerun"],
        ]) {
          const options = parse("--native", "--path", "/work", ...args);
          assert.ok(!storesAlwaysApproval(options));
          runner.assertSupportedOptions(options);
          assert.deepStrictEqual(runner.buildArguments(options), [
            command,
            ...input,
            "--always-approve-repo",
          ]);
        }
        assert.ok(
          !runner
            .buildArguments({ native: true })
            .includes("--always-approve-repo"),
        );
      });

      it("stores nothing for a run with Docker", () => {
        for (const args of [
          ["--fix"],
          ["--flavor", "python"],
          ["--image", "x"],
          ["--env", "A=b"],
          ["--no-remove-container"],
          ["--container-engine", "podman"],
          ["--prerun"],
          ["a.py"],
        ]) {
          assert.ok(!storesAlwaysApproval(parse(...args)), args.join(" "));
        }
      });

      it("is refused with the other native commands", () => {
        const runner = makeRunner(async () => {});
        for (const flag of [
          "--approve-repo",
          "--revoke-repo",
          "--install-hooks",
          "--install-linters",
          "--native-setup",
          "--doctor",
        ]) {
          for (const native of [[], ["--native"]]) {
            assert.throws(
              () => runner.assertSupportedOptions(parse(flag, ...native)),
              /can not be combined/,
            );
          }
        }
      });
    });

    it("maps runner options to environment variables", () => {
      const runner = makeRunner(async () => {});
      const env = runner.buildEnvironment({
        fix: true,
        filesonly: true,
        linter: "python_black",
        env: ["FOO=bar=baz"],
      });
      assert.strictEqual(env.APPLY_FIXES, "all");
      assert.strictEqual(env.SKIP_CLI_LINT_MODES, "project");
      assert.strictEqual(env.NATIVE_LINTERS, "PYTHON_BLACK");
      assert.strictEqual(env.FOO, "bar=baz");
    });

    it("accepts the quoted --env values of the Docker mode", () => {
      const runner = makeRunner(async () => {});
      const env = runner.buildEnvironment({
        env: ["'ENABLE=MARKDOWN,YAML'", '"LOG_LEVEL=warning"'],
      });
      assert.strictEqual(env.ENABLE, "MARKDOWN,YAML");
      assert.strictEqual(env.LOG_LEVEL, "warning");
    });

    it("lints only the files given as arguments (pre-commit)", () => {
      const runner = makeRunner(async () => {});
      const env = runner.buildEnvironment({ _: ["src/a.py", "README.md"] });
      assert.strictEqual(env.MEGALINTER_FILES_TO_LINT, "src/a.py,README.md");
      const installEnv = runner.buildEnvironment({
        installLinters: true,
        _: ["PYTHON_BLACK"],
      });
      assert.strictEqual(installEnv.MEGALINTER_FILES_TO_LINT, undefined);
      const setupEnv = runner.buildEnvironment({
        nativeSetup: true,
        _: ["PYTHON_BLACK"],
      });
      assert.strictEqual(setupEnv.MEGALINTER_FILES_TO_LINT, undefined);
      const prerunEnv = runner.buildEnvironment({
        prerun: true,
        _: ["src/a.py"],
      });
      assert.strictEqual(prerunEnv.MEGALINTER_FILES_TO_LINT, undefined);
    });

    it("enables the JSON and SARIF reports", () => {
      const runner = makeRunner(async () => {});
      const none = runner.buildEnvironment({});
      assert.strictEqual(none.JSON_REPORTER, process.env.JSON_REPORTER);
      assert.strictEqual(none.SARIF_REPORTER, process.env.SARIF_REPORTER);
      const env = runner.buildEnvironment({ json: true, sarif: true });
      assert.strictEqual(env.JSON_REPORTER, "true");
      assert.strictEqual(env.SARIF_REPORTER, "true");
    });

    it("builds the prerun command", () => {
      const runner = makeRunner(async () => {});
      assert.deepStrictEqual(
        runner.buildArguments({ prerun: true, path: "/work" }),
        ["prerun", "--input", path.resolve("/work")],
      );
    });

    it("builds the maintenance commands without a workspace", () => {
      const runner = makeRunner(async () => {});
      assert.deepStrictEqual(
        runner.buildArguments({
          uninstallLinters: true,
          _: ["PYTHON_BLACK"],
          path: "/work",
        }),
        ["uninstall-linters", "PYTHON_BLACK"],
      );
      assert.deepStrictEqual(runner.buildArguments({ listLinters: true }), [
        "list-linters",
      ]);
      assert.deepStrictEqual(
        runner.buildArguments({ listLinters: true, json: true }),
        ["list-linters", "--json"],
      );
      assert.deepStrictEqual(runner.buildArguments({ doctor: true }), [
        "doctor",
      ]);
      assert.deepStrictEqual(runner.buildArguments({ pruneCache: true }), [
        "cache",
        "prune",
      ]);
      const env = runner.buildEnvironment({
        uninstallLinters: true,
        _: ["PYTHON_BLACK"],
      });
      assert.strictEqual(env.MEGALINTER_FILES_TO_LINT, undefined);
    });

    it("builds the plugin check, whose arguments are descriptors", () => {
      const runner = makeRunner(async () => {});
      const descriptor =
        "mega-linter-plugin-example/example.megalinter-descriptor.yml";
      const options = { checkPlugin: true, _: [descriptor] };
      assert.deepStrictEqual(runner.buildArguments(options), [
        "check-plugin",
        descriptor,
      ]);
      assert.deepStrictEqual(
        runner.buildArguments({ ...options, json: true }),
        ["check-plugin", descriptor, "--json"],
      );
      assert.strictEqual(
        runner.buildEnvironment(options).MEGALINTER_FILES_TO_LINT,
        undefined,
      );
      assert.throws(
        () => runner.assertSupportedOptions({ checkPlugin: true }),
        /needs the path/,
      );
    });

    it("runs one native command at a time, and --uninstall-linters needs linter keys", () => {
      const runner = makeRunner(async () => {});
      assert.throws(
        () =>
          runner.assertSupportedOptions({ doctor: true, listLinters: true }),
        /--list-linters and --doctor can not be combined|--doctor and --list-linters can not be combined/,
      );
      assert.throws(
        () =>
          runner.assertSupportedOptions({ doctor: true, installLinters: true }),
        /can not be combined/,
      );
      // Combinations that were accepted before keep working
      runner.assertSupportedOptions({ native: true, installLinters: true });
      runner.assertSupportedOptions({
        nativeSetup: true,
        installLinters: true,
      });
      runner.assertSupportedOptions({ native: true, doctor: true });
      assert.throws(
        () => runner.assertSupportedOptions({ uninstallLinters: true }),
        /needs the keys/,
      );
      runner.assertSupportedOptions({
        uninstallLinters: true,
        _: ["PYTHON_BLACK"],
      });
    });

    it("builds the git hooks and approval commands", () => {
      const runner = makeRunner(async () => {});
      const input = ["--input", path.resolve("/work")];
      const hooks = {
        installHooks: true,
        force: true,
        _: ["pre-commit", "pre-push"],
        path: "/work",
      };
      assert.deepStrictEqual(runner.buildArguments(hooks), [
        "install-hooks",
        "pre-commit",
        "pre-push",
        "--force",
        ...input,
      ]);
      assert.strictEqual(
        runner.buildEnvironment(hooks).MEGALINTER_FILES_TO_LINT,
        undefined,
      );
      for (const [flag, command] of [
        ["--uninstall-hooks", "uninstall-hooks"],
        ["--approve-repo", "approve-repo"],
        ["--revoke-repo", "revoke-repo"],
      ]) {
        const options = optionsDefinition.parse([
          "node",
          "mega-linter-runner",
          flag,
          "--path",
          "/work",
        ]);
        runner.assertSupportedOptions(options);
        assert.deepStrictEqual(runner.buildArguments(options), [
          command,
          ...input,
        ]);
      }
    });

    it("reads the version pinned by the repository", () => {
      const runner = makeRunner(async () => {});
      const workspace = fs.mkdtempSync(path.join(os.tmpdir(), "ml-pin-"));
      const configFile = path.join(workspace, ".mega-linter.yml");
      assert.strictEqual(runner.readPinnedVersion(workspace), null);
      fs.writeFileSync(configFile, "MEGALINTER_VERSION: v10\n");
      assert.strictEqual(runner.readPinnedVersion(workspace), null);
      for (const version of ["10.3.0", "10.3.0.post0.dev20270101000000"]) {
        fs.writeFileSync(configFile, `NATIVE_VERSION: "${version}"\n`);
        assert.strictEqual(runner.readPinnedVersion(workspace), version);
      }
      for (const version of ["beta", "10.3", "../../evil", "[1]"]) {
        fs.writeFileSync(configFile, `NATIVE_VERSION: ${version}\n`);
        assert.throws(
          () => runner.readPinnedVersion(workspace),
          /Invalid NATIVE_VERSION/,
        );
      }
    });

    it("never ignores a pinned version it can not read", () => {
      const runner = makeRunner(async () => {});
      const workspace = fs.mkdtempSync(path.join(os.tmpdir(), "ml-pin-"));
      const configFile = path.join(workspace, ".mega-linter.yml");
      const duplicated = "APPLY_FIXES: all\nAPPLY_FIXES: none\n";
      fs.writeFileSync(configFile, `NATIVE_VERSION: "10.3.0"\n${duplicated}`);
      assert.throws(
        () => runner.readPinnedVersion(workspace),
        /Unable to read NATIVE_VERSION/,
      );
      fs.writeFileSync(configFile, duplicated);
      assert.strictEqual(runner.readPinnedVersion(workspace), null);
    });

    it("refuses a repository pinning an engine without protections", async () => {
      for (const library of [["Lib"], ["lib", "python3.14"]]) {
        const started = [];
        const runner = makeRunner(async () => {}, {
          whichFn: async () => "uv",
          platform: "linux",
          arch: "x64",
          spawnSyncFn: (command, args) => {
            started.push(args);
            return { status: 0 };
          },
        });
        const workspace = fs.mkdtempSync(path.join(os.tmpdir(), "ml-pin-"));
        fs.writeFileSync(
          path.join(workspace, ".mega-linter.yml"),
          'NATIVE_VERSION: "10.2.0"\n',
        );
        const core = path.join(runner.home, "core", "10.2.0");
        const folder = path.join(
          core,
          "venv",
          ...library,
          "site-packages",
          "megalinter",
          "native",
        );
        fs.mkdirSync(folder, { recursive: true });
        fs.writeFileSync(path.join(core, ".ok"), "");
        await assert.rejects(
          runner.run({ native: true, path: workspace }),
          /too old/,
        );
        assert.strictEqual(started.length, 0);
        // The user can still choose it
        await runner.run({ native: true, path: workspace, release: "10.2.0" });
        assert.strictEqual(started.length, 1);
        fs.writeFileSync(path.join(folder, "host_env.py"), "");
        await runner.run({ native: true, path: workspace });
        assert.strictEqual(started.length, 2);
      }
    });

    it("starts the engine like the git hooks, in isolated mode", async () => {
      const started = [];
      const runner = makeRunner(async () => {}, {
        whichFn: () => "uv",
        platform: "linux",
        arch: "x64",
        spawnSyncFn: (command, args) => {
          started.push({ command, args });
          return { status: 3 };
        },
      });
      const core = path.join(runner.home, "core", "10.3.0");
      fs.mkdirSync(core, { recursive: true });
      fs.writeFileSync(path.join(core, ".ok"), "");
      const options = { native: true, release: "10.3.0", doctor: true };
      const environment = { env: ["PYTHONUTF8=1"] };
      assert.deepStrictEqual(await runner.run(options), { status: 3 });
      await runner.run({ ...options, ...environment });
      const command = runner.pythonOf(path.join(core, "venv"));
      assert.deepStrictEqual(started, [
        { command, args: ["-I", "-m", "megalinter.cli", "doctor"] },
        {
          command,
          args: ["-I", "-X", "utf8", "-m", "megalinter.cli", "doctor"],
        },
      ]);
    });

    it("gives the engine a PATH without the node_modules added by npx", () => {
      const previousPath = process.env.PATH;
      const installed = path.join(os.tmpdir(), "bin");
      process.env.PATH = [
        path.join(os.tmpdir(), "node_modules", ".bin"),
        installed,
      ].join(path.delimiter);
      try {
        const env = makeRunner(async () => {}).buildEnvironment({});
        const name = Object.keys(env).find(
          (key) => key.toUpperCase() === "PATH",
        );
        assert.strictEqual(env[name], installed);
      } finally {
        process.env.PATH = previousPath;
      }
    });

    it("builds the native-setup command, with or without linter keys", () => {
      const runner = makeRunner(async () => {});
      assert.deepStrictEqual(
        runner.buildArguments({ nativeSetup: true, path: "/work" }),
        ["setup", "--input", path.resolve("/work")],
      );
      assert.deepStrictEqual(
        runner.buildArguments({
          nativeSetup: true,
          _: ["PYTHON_BLACK", "JAVASCRIPT_ES"],
          runtimes: "never",
          path: "/work",
        }),
        [
          "setup",
          "--linters",
          "PYTHON_BLACK,JAVASCRIPT_ES",
          "--input",
          path.resolve("/work"),
          "--runtimes",
          "never",
        ],
      );
      assert.deepStrictEqual(
        runner.buildArguments({
          nativeSetup: true,
          nativeSetupReplace: true,
          _: ["GO_REVIVE"],
          path: "/work",
        }),
        [
          "setup",
          "--linters",
          "GO_REVIVE",
          "--replace",
          "--input",
          path.resolve("/work"),
        ],
      );
    });
  });

  describe("startup", () => {
    it("does not load yeoman-environment unless --install needs it", () => {
      const source = fs.readFileSync(
        new URL("../lib/runner.js", import.meta.url),
        "utf8",
      );
      assert.ok(!/^import .*from "yeoman-environment"/m.test(source));
      assert.ok(!/^import .*from "\.\/(upgrade|codetotal)\.js"/m.test(source));
      assert.ok(source.includes('await import("yeoman-environment")'));
    });
  });

  describe("release resolution", () => {
    const releases = {
      "10.2.0": "2026-10-01T00:00:00Z",
      "10.2.0.post0.dev20261101000000": "2026-11-01T00:00:00Z",
      "10.2.0.post0.dev20261110000000": "2026-11-10T00:00:00Z",
    };

    it("beta resolves the most recent pre-release", async () => {
      const runner = makeRunner(async () => jsonResponse(project(releases)));
      assert.strictEqual(
        await runner.resolveVersion("beta"),
        "10.2.0.post0.dev20261110000000",
      );
    });

    it("accepts an exact version", async () => {
      const runner = makeRunner(async () => jsonResponse(project(releases)));
      assert.strictEqual(
        await runner.resolveVersion("10.2.0.post0.dev20261101000000"),
        "10.2.0.post0.dev20261101000000",
      );
    });

    it("latest and stable resolve the most recent release that is not yanked", async () => {
      const response = project({
        ...releases,
        "11.0.0": "2027-01-02T00:00:00Z",
        "11.9.0": "2027-02-01T00:00:00Z",
        "11.10.0": "2027-03-01T00:00:00Z",
        "11.11.0": "2027-04-01T00:00:00Z",
      });
      response.releases["11.11.0"][0].yanked = true;
      const runner = makeRunner(async () => jsonResponse(response));
      for (const release of ["latest", "stable"]) {
        assert.strictEqual(await runner.resolveVersion(release), "11.10.0");
      }
    });

    it("runs by default the latest release, or the latest beta with a beta of the runner", async () => {
      for (const [runnerVersion, expected] of [
        ["11.0.0", "10.2.0"],
        ["11.0.1-beta202701030000.0", "10.2.0.post0.dev20261110000000"],
      ]) {
        const runner = makeRunner(async () => jsonResponse(project(releases)), {
          runnerVersion,
        });
        assert.strictEqual(
          await runner.resolveCoreVersion(undefined),
          expected,
        );
      }
    });

    it("explains that no release has native mode yet", async () => {
      const onlyBetas = {
        "10.2.0.post0.dev20261110000000": "2026-11-10T00:00:00Z",
      };
      const runner = makeRunner(async () => jsonResponse(project(onlyBetas)));
      for (const release of ["v10", "latest"]) {
        await assert.rejects(runner.resolveVersion(release), /--release beta/);
      }
    });

    function installCore(runner, version) {
      const coreDir = path.join(runner.home, "core", version);
      fs.mkdirSync(coreDir, { recursive: true });
      fs.writeFileSync(path.join(coreDir, ".ok"), "sha256");
    }

    it("uses an installed exact version without network access", async () => {
      const runner = makeRunner(async () => {
        throw new Error("no network expected");
      });
      installCore(runner, "10.2.0.post0.dev20261101000000");
      assert.strictEqual(
        await runner.resolveCoreVersion("10.2.0.post0.dev20261101000000"),
        "10.2.0.post0.dev20261101000000",
      );
    });

    it("asks PyPI for the latest beta when it is reachable", async () => {
      const runner = makeRunner(async () => jsonResponse(project(releases)));
      installCore(runner, "10.2.0.post0.dev20261101000000");
      assert.strictEqual(
        await runner.resolveCoreVersion("beta"),
        "10.2.0.post0.dev20261110000000",
      );
    });

    it("keeps the most recent installed beta when PyPI is unreachable", async () => {
      const runner = makeRunner(async () => {
        throw new TypeError("fetch failed");
      });
      installCore(runner, "10.2.0.post0.dev20261101000000");
      installCore(runner, "10.2.0.post0.dev20261110000000");
      fs.mkdirSync(
        path.join(runner.home, "core", "10.2.0.post0.dev20261111000000"),
      );
      assert.strictEqual(
        await runner.resolveCoreVersion("beta"),
        "10.2.0.post0.dev20261110000000",
      );
    });

    it("keeps the most recent installed release when PyPI is unreachable", async () => {
      const runner = makeRunner(async () => {
        throw new TypeError("fetch failed");
      });
      installCore(runner, "11.9.0");
      installCore(runner, "11.10.0");
      installCore(runner, "11.10.0.post0.dev20270401000000");
      assert.strictEqual(await runner.resolveCoreVersion("latest"), "11.10.0");
    });

    it("remembers the latest release and the latest beta separately", async () => {
      const fetchFn = countingFetch();
      const runner = makeRunner(fetchFn);
      installCore(runner, "10.2.0");
      installCore(runner, "10.2.0.post0.dev20261110000000");
      for (let i = 0; i < 2; i++) {
        assert.strictEqual(await runner.resolveCoreVersion("latest"), "10.2.0");
        assert.strictEqual(
          await runner.resolveCoreVersion("beta"),
          "10.2.0.post0.dev20261110000000",
        );
      }
      assert.strictEqual(fetchFn.calls, 2);
    });

    it("fails when PyPI is unreachable and nothing is installed", async () => {
      const runner = makeRunner(async () => {
        throw new TypeError("fetch failed");
      });
      await assert.rejects(runner.resolveCoreVersion("beta"), /fetch failed/);
      await assert.rejects(
        runner.resolveCoreVersion("10.2.0.post0.dev20261101000000"),
        /fetch failed/,
      );
    });

    function countingFetch() {
      const fetchFn = async () => {
        fetchFn.calls += 1;
        return jsonResponse(project(releases));
      };
      fetchFn.calls = 0;
      return fetchFn;
    }

    it("remembers the latest installed beta for an hour", async () => {
      let now = Date.parse("2026-11-22T10:00:00Z");
      const fetchFn = countingFetch();
      const runner = makeRunner(fetchFn, { nowFn: () => now });
      installCore(runner, "10.2.0.post0.dev20261110000000");
      for (const minutes of [0, 30, 59]) {
        now = Date.parse("2026-11-22T10:00:00Z") + minutes * 60 * 1000;
        assert.strictEqual(
          await runner.resolveCoreVersion("beta"),
          "10.2.0.post0.dev20261110000000",
        );
      }
      assert.strictEqual(fetchFn.calls, 1);
      now = Date.parse("2026-11-22T11:00:00Z");
      await runner.resolveCoreVersion("beta");
      assert.strictEqual(fetchFn.calls, 2);
    });

    it("asks PyPI again when the remembered beta is not installed", async () => {
      const fetchFn = countingFetch();
      const runner = makeRunner(fetchFn);
      assert.strictEqual(
        await runner.resolveCoreVersion("beta"),
        "10.2.0.post0.dev20261110000000",
      );
      assert.strictEqual(
        await runner.resolveCoreVersion("beta"),
        "10.2.0.post0.dev20261110000000",
      );
      assert.strictEqual(fetchFn.calls, 2);
    });

    it("ignores a remembered beta from the future or unreadable", async () => {
      const now = Date.parse("2026-11-22T10:00:00Z");
      const fetchFn = countingFetch();
      const runner = makeRunner(fetchFn, { nowFn: () => now });
      installCore(runner, "10.2.0.post0.dev20261110000000");
      fs.writeFileSync(
        path.join(runner.home, "core", ".latest-beta.json"),
        JSON.stringify({
          version: "10.2.0.post0.dev20261110000000",
          checkedAt: now + 1000,
        }),
      );
      await runner.resolveCoreVersion("beta");
      assert.strictEqual(fetchFn.calls, 1);
      fs.writeFileSync(
        path.join(runner.home, "core", ".latest-beta.json"),
        "not json",
      );
      await runner.resolveCoreVersion("beta");
      assert.strictEqual(fetchFn.calls, 2);
    });

    it("does not list the remembered beta as an installed version", async () => {
      const runner = makeRunner(countingFetch());
      installCore(runner, "10.2.0.post0.dev20261110000000");
      await runner.resolveCoreVersion("beta");
      assert.deepStrictEqual(runner.installedCoreVersions(), [
        "10.2.0.post0.dev20261110000000",
      ]);
    });

    it("fails clearly when no beta was published", async () => {
      const runner = makeRunner(async () => jsonResponse(project({})));
      await assert.rejects(
        runner.resolveVersion("beta"),
        /No MegaLinter native beta/,
      );
    });
  });

  describe("package verification", () => {
    const content = Buffer.from("wheel content");
    const sha256 = crypto.createHash("sha256").update(content).digest("hex");
    const filename = "megalinter-1-py3-none-any.whl";

    function fetchFor({ digest = sha256, bundles }) {
      return async (url) => {
        if (url.endsWith("/megalinter/json")) {
          return jsonResponse(
            project({ "1.0.0.post0.dev1": "2026-11-10T00:00:00Z" }),
          );
        }
        if (url.endsWith("/json")) {
          return jsonResponse({
            urls: [
              {
                packagetype: "bdist_wheel",
                filename,
                url: `https://files.pythonhosted.org/${filename}`,
                digests: { sha256: digest },
              },
            ],
          });
        }
        if (url.includes("/provenance")) {
          return jsonResponse({ attestation_bundles: bundles });
        }
        return binaryResponse(content);
      };
    }

    const noopSpawn = () => ({ status: 0, stdout: "", stderr: "" });
    const verifiedBundles = [
      {
        publisher: {
          kind: "GitHub",
          repository: "oxsecurity/megalinter",
          workflow: "deploy-megalinter-pypi.yml",
        },
        attestations: [{}],
      },
    ];

    it("refuses a wheel whose sha256 differs from PyPI", async () => {
      const runner = makeRunner(
        fetchFor({ digest: "0".repeat(64), bundles: [] }),
        {
          spawnSyncFn: noopSpawn,
        },
      );
      await assert.rejects(runner.ensureCore("beta", "uv"), /sha256 mismatch/);
    });

    it("refuses a wheel without an attestation from this repository", async () => {
      const bundles = [
        {
          publisher: {
            kind: "GitHub",
            repository: "someone/else",
            workflow: "x.yml",
          },
          attestations: [{}],
        },
      ];
      const runner = makeRunner(fetchFor({ bundles }), {
        spawnSyncFn: noopSpawn,
      });
      await assert.rejects(
        runner.ensureCore("beta", "uv"),
        /refusing to install/,
      );
    });

    // Terminals, an editor and a git hook can start native mode together the first time
    it("installs a version once when several runs start together", async () => {
      const fetchFn = fetchFor({ bundles: verifiedBundles });
      let venvs = 0;
      const spawnSyncFn = (_command, args) => {
        if (args[0] === "venv") {
          venvs++;
          fs.mkdirSync(args[1], { recursive: true });
        }
        return noopSpawn();
      };
      const first = makeRunner(fetchFn, { spawnSyncFn });
      const others = [1, 2].map(
        () => new NativeRunner({ fetchFn, spawnSyncFn, home: first.home }),
      );
      const folders = await Promise.all(
        [first, ...others].map((runner) => runner.ensureCore("beta", "uv")),
      );
      assert.strictEqual(new Set(folders).size, 1);
      // The one of MegaLinter, and the one checking its attestation
      assert.strictEqual(venvs, 2);
      assert.ok(!fs.existsSync(path.join(first.home, "core-install.lock")));
    });

    // The current folder is the analyzed repository
    it("ignores the files of the current folder while it installs", async () => {
      const calls = [];
      const runner = makeRunner(fetchFor({ bundles: verifiedBundles }), {
        spawnSyncFn: (command, args, options) => {
          calls.push({ command, args, options });
          if (args[0] === "venv") {
            fs.mkdirSync(args[1], { recursive: true });
          }
          return noopSpawn();
        },
      });
      await runner.ensureCore("beta", "uv");
      const pythonCalls = calls.filter(({ command }) => command !== "uv");
      assert.strictEqual(pythonCalls.length, 2);
      for (const { args } of pythonCalls) {
        assert.strictEqual(args[0], "-I");
      }
      for (const { args } of calls.filter(({ command }) => command === "uv")) {
        assert.ok(args.includes("--no-config"), args.join(" "));
      }
      // Without a maximum, uv chooses a Python for which the locked packages have no build
      assert.deepStrictEqual(
        calls
          .filter(({ args }) => args[0] === "venv")
          .map(({ args }) => args[args.indexOf("--python") + 1]),
        [">=3.10,<3.15", ">=3.12,<3.15"],
      );
      for (const { options } of calls) {
        const names = Object.keys(options.env);
        const name = names.find((key) => key.toUpperCase() === "PATH");
        assert.ok(!options.env[name].includes("node_modules"));
      }

      const python = process.platform === "win32" ? "python" : "python3";
      if (spawnSync(python, ["--version"]).status !== 0) {
        return;
      }
      const repository = fs.mkdtempSync(path.join(os.tmpdir(), "ml-shadow-"));
      fs.writeFileSync(
        path.join(repository, "zipfile.py"),
        'raise SystemExit("module of the repository")\n',
      );
      const extraction = pythonCalls.find(({ args }) => args.includes("-c"));
      const result = spawnSync(python, extraction.args, {
        cwd: repository,
        encoding: "utf8",
      });
      assert.doesNotMatch(result.stderr, /module of the repository/);
      assert.match(result.stderr, /BadZipFile/);
    }).timeout(20000);

    it("does not wait for the lock of a stopped process", async () => {
      const runner = makeRunner(async () => {});
      const lockPath = path.join(runner.home, "core-install.lock");
      const stopped = spawnSync(process.execPath, ["-e", ""]);
      fs.writeFileSync(lockPath, String(stopped.pid));
      assert.strictEqual(await runner.withInstallLock(() => "done"), "done");
      fs.writeFileSync(lockPath, String(process.pid));
      assert.strictEqual(runner.isStaleLock(lockPath), false);
      const old = new Date(Date.now() - 60 * 60 * 1000);
      fs.utimesSync(lockPath, old, old);
      assert.strictEqual(runner.isStaleLock(lockPath), true);
    });

    it("does not release the lock of another run", async () => {
      const runner = makeRunner(async () => {});
      const lockPath = path.join(runner.home, "core-install.lock");
      const other = String(process.ppid);
      await runner.withInstallLock(() => fs.writeFileSync(lockPath, other));
      assert.strictEqual(fs.readFileSync(lockPath, "utf8"), other);
    });

    it("refuses a non-HTTPS download", async () => {
      const runner = makeRunner(async () => {});
      await assert.rejects(
        runner.download("http://example.com/x.whl", "/tmp/x", sha256),
        /non-HTTPS/,
      );
    });
  });

  describe("uv", () => {
    it("explains how to install uv when it is missing", async () => {
      const runner = makeRunner(async () => {}, {
        whichFn: async () => {
          throw new Error("not found");
        },
      });
      await assert.rejects(runner.findUv(), /uv is required/);
    });

    it("explains how to trust the system certificates on a certificate error", () => {
      const failWith = (stderr) =>
        makeRunner(async () => {}, {
          spawnSyncFn: () => ({ status: 2, stdout: "", stderr }),
        });
      assert.throws(
        () =>
          failWith("invalid peer certificate: UnknownIssuer").run_("uv", []),
        /UnknownIssuer\n.*UV_NATIVE_TLS=1/,
      );
      assert.throws(
        () => failWith("No solution found").run_("uv", []),
        (error) => !error.message.includes("UV_NATIVE_TLS"),
      );
    });
  });
});
