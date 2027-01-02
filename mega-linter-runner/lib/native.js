// cspell:ignore packagetype bdist (PyPI JSON API fields)
// Run MegaLinter natively (without Docker)
//
// The runner does not lint anything itself: it installs the `megalinter` Python package of the
// requested channel from PyPI in ~/.megalinter/core/<version>, then hands over to its `megalinter`
// command (`megalinter run`, `megalinter install-linters`, `megalinter doctor`...).
//
// The package is verified before it is installed:
//   1. its sha256 must match the PyPI metadata
//   2. its PyPI attestation (PEP 740, sigstore) must prove it was published by the
//      deploy-megalinter-pypi.yml workflow of oxsecurity/megalinter
//   3. its dependencies are installed with --require-hashes from the lock it contains
import * as crypto from "crypto";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { spawnSync } from "child_process";
import { load as yamlLoad } from "js-yaml";
import { fileURLToPath } from "url";
import { expandEnvEntries } from "./env-parser.js";
import { safePathEnvironment, which } from "./which.js";

const PYPI_PROJECT_URL = "https://pypi.org/pypi/megalinter";
const PYPI_INTEGRITY_URL = "https://pypi.org/integrity/megalinter";
const PUBLISHER_REPOSITORY = "oxsecurity/megalinter";
const PUBLISHER_WORKFLOW = "deploy-megalinter-pypi.yml";
const PUBLISHER_IDENTITY = `https://github.com/${PUBLISHER_REPOSITORY}/.github/workflows/${PUBLISHER_WORKFLOW}@refs/heads/main`;
const VERIFIER_LOCK = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "native-verifier.requirements.lock",
);
const RUNNER_VERSION = JSON.parse(
  fs.readFileSync(new URL("../package.json", import.meta.url), "utf8"),
).version;
// Versions that move: the one found on PyPI is remembered for an hour, so that frequent runs
// (pre-commit hooks) do not download the list of all the releases of the project each time
const MOVING_RELEASES = {
  beta: { checkFile: ".latest-beta.json", matches: isPreRelease },
  latest: {
    checkFile: ".latest-release.json",
    matches: (version) => !isPreRelease(version),
  },
};
const LATEST_CHECK_INTERVAL_MS = 60 * 60 * 1000;
// The locked packages have no build for the next Python version: uv would choose it, as it takes the latest one.
// Same maximum as PYTHON_MAXIMUM in megalinter/native/methods.py
const PYTHON_MAXIMUM = "<3.15";
const INSTALL_LOCK_FILE = "core-install.lock";
const INSTALL_POLL_MS = 500;
// Far longer than an installation, even with a slow network: an older lock was left by a
// stopped process whose number is used again
const INSTALL_LOCK_MAX_AGE_MS = 30 * 60 * 1000;
const CONFIG_FILE_NAMES = [
  ".mega-linter.yml",
  ".megalinter.yml",
  ".mega-linter.yaml",
  ".megalinter.yaml",
  ".config/mega-linter.yml",
  ".config/megalinter.yml",
  ".config/mega-linter.yaml",
  ".config/megalinter.yaml",
  ".config/.mega-linter.yml",
  ".config/.megalinter.yml",
  ".config/.mega-linter.yaml",
  ".config/.megalinter.yaml",
];
const PINNED_VERSION_REGEX = /^\d+\.\d+\.\d+(\.post\d+\.dev\d+)?$/;
// File of the engine since it ignores the settings of a repository acting on the machine:
// a repository must not be able to pin an older version
const GUARDED_ENGINE_FILE = ["megalinter", "native", "host_env.py"];
const RUNTIME_POLICIES = ["ask", "auto", "never"];
// Options that only make sense with a container
const DOCKER_ONLY_OPTIONS = [
  ["image", "--image"],
  ["platform", "--platform"],
  ["containerName", "--container-name"],
  ["nodockerpull", "--nodockerpull"],
  ["noRemoveContainer", "--no-remove-container"],
  ["userMap", "--user-map"],
  ["noUserMap", "--no-user-map"],
  ["flavor", "--flavor"],
];
// The command line parses --no-x as x: false
const DOCKER_ONLY_NEGATED_OPTIONS = [
  ["removeContainer", "--no-remove-container"],
  ["userMap", "--no-user-map"],
];
// Options that each select one command of the `megalinter` Python CLI (`--native` is `run`)
const LEGACY_COMMAND_KEYS = ["nativeSetup", "installLinters"];
const NATIVE_COMMAND_OPTIONS = [
  ["nativeSetup", "--native-setup"],
  ["installLinters", "--install-linters"],
  ["uninstallLinters", "--uninstall-linters"],
  ["installHooks", "--install-hooks"],
  ["uninstallHooks", "--uninstall-hooks"],
  ["approveRepo", "--approve-repo"],
  ["alwaysApproveRepo", "--always-approve-repo"],
  ["revokeRepo", "--revoke-repo"],
  ["listLinters", "--list-linters"],
  ["doctor", "--doctor"],
  ["checkPlugin", "--check-plugin"],
  ["pruneCache", "--prune-cache"],
];
// Options asking for a run: with one of them and without --native, it is a run with Docker
const RUN_OPTIONS = [
  "fix",
  "filesonly",
  "json",
  "sarif",
  "linter",
  "env",
  "timeout",
  "prerun",
];
const UV_INSTALL_HELP = {
  win32: "winget install --id astral-sh.uv -e",
  darwin: "brew install uv",
  linux:
    "pipx install uv (or see https://docs.astral.sh/uv/getting-started/installation/)",
};

const CERTIFICATE_ERROR_REGEX =
  /UnknownIssuer|SELF_SIGNED_CERT_IN_CHAIN|UNABLE_TO_GET_ISSUER_CERT_LOCALLY|UNABLE_TO_VERIFY_LEAF_SIGNATURE/;
const CERTIFICATE_ERROR_HELP =
  "The certificate of the server is not trusted, probably because your network or antivirus inspects HTTPS connections. " +
  "Set UV_NATIVE_TLS=1 (uv), and NODE_USE_SYSTEM_CA=1 or NODE_EXTRA_CA_CERTS=<certificates file> (npm), then run the same command again. " +
  "See https://megalinter.io/latest/install-native/#corporate-proxies";

// X.Y.Z.post0.devYYYYMMDDHHMMSS
function isPreRelease(version) {
  return version.includes(".dev");
}

// Most recent first
function compareReleases(a, b) {
  return b.localeCompare(a, "en", { numeric: true });
}

// --always-approve-repo alone is stored on this machine. With --native it applies to the run,
// and it changes nothing with Docker, where the configuration of the repository is never
// restricted
export function storesAlwaysApproval(options) {
  return (
    options.alwaysApproveRepo === true &&
    options.native !== true &&
    (options._ || []).length === 0 &&
    (options.containerEngine || "docker") === "docker" &&
    !RUN_OPTIONS.some((key) => options[key]) &&
    !DOCKER_ONLY_OPTIONS.some(([key]) => options[key]) &&
    !DOCKER_ONLY_NEGATED_OPTIONS.some(([key]) => options[key] === false)
  );
}

export class NativeRunner {
  constructor({
    spawnSyncFn,
    fetchFn,
    whichFn,
    home,
    platform,
    arch,
    nowFn,
    runnerVersion,
  } = {}) {
    this.spawnSyncFn = spawnSyncFn || spawnSync;
    this.nowFn = nowFn || Date.now;
    this.fetchFn = fetchFn || globalThis.fetch;
    this.whichFn = whichFn || which;
    this.runnerVersion = runnerVersion || RUNNER_VERSION;
    this.platform = platform || process.platform;
    this.arch = arch || process.arch;
    this.home =
      home ||
      process.env.MEGALINTER_HOME ||
      path.join(os.homedir(), ".megalinter");
  }

  // cryptography, needed to verify the attestation of the megalinter package (sigstore) and
  // by MegaLinter itself, publishes no build for Intel Macs since version 49, and the older
  // versions have known vulnerabilities in certificate verification. Node.js reports x64 on
  // an Apple Silicon Mac when it runs under Rosetta: the hardware is asked instead
  assertSupportedPlatform() {
    if (this.platform !== "darwin" || this.arch !== "x64") {
      return;
    }
    const appleSilicon = this.spawnSyncFn(
      "/usr/sbin/sysctl",
      ["-n", "hw.optional.arm64"],
      {
        encoding: "utf8",
      },
    );
    if (String(appleSilicon.stdout || "").trim() === "1") {
      return;
    }
    throw new Error(
      "Native mode is not available on Intel Macs: cryptography, used to verify the MegaLinter package and by MegaLinter itself, no longer publishes builds for them. Use Docker (npx mega-linter-runner without --native).",
    );
  }

  assertSupportedOptions(options) {
    const dockerOnly =
      DOCKER_ONLY_OPTIONS.find(([key]) => options[key]) ||
      DOCKER_ONLY_NEGATED_OPTIONS.find(([key]) => options[key] === false);
    if (dockerOnly) {
      throw new Error(
        `${dockerOnly[1]} is only available with Docker: it can not be used with --native or --install-linters`,
      );
    }
    if (options.containerEngine && options.containerEngine !== "docker") {
      throw new Error(
        "--container-engine is only available with Docker: it can not be used with --native or --install-linters",
      );
    }
    // --native-setup and --install-linters keep their precedence when combined with each other
    // or with --native: only the newer commands are strict
    const commands = NATIVE_COMMAND_OPTIONS.filter(
      ([key]) => options[key] === true,
    );
    if (
      commands.length > 1 &&
      commands.some(([key]) => !LEGACY_COMMAND_KEYS.includes(key))
    ) {
      throw new Error(
        `${commands.map(([, flag]) => flag).join(" and ")} can not be combined: run them one after the other`,
      );
    }
    if (options.uninstallLinters === true && (options._ || []).length === 0) {
      throw new Error(
        "--uninstall-linters needs the keys of the linters to remove (example: --uninstall-linters PYTHON_BLACK)",
      );
    }
    if (options.checkPlugin === true && (options._ || []).length === 0) {
      throw new Error(
        "--check-plugin needs the path or the https URL of a plugin descriptor (example: --check-plugin mega-linter-plugin-example/example.megalinter-descriptor.yml)",
      );
    }
    if (options.nativeSetup === true && options.trustRepoCommands === true) {
      throw new Error(
        "--trust-repo-commands is not available with --native-setup: set up native mode, then run `--native --trust-repo-commands`",
      );
    }
    if (options.runtimes && !RUNTIME_POLICIES.includes(options.runtimes)) {
      throw new Error(
        `Invalid --runtimes value: ${options.runtimes}. Allowed values: ${RUNTIME_POLICIES.join(", ")}`,
      );
    }
  }

  // The positional arguments of these commands are linter keys or hooks, not files to lint
  isLinterManagement(options) {
    return (
      options.installLinters === true ||
      options.nativeSetup === true ||
      options.uninstallLinters === true ||
      options.installHooks === true
    );
  }

  buildEnvironment(options) {
    // The engine searches uv, git and the tools of the machine in PATH
    const env = safePathEnvironment();
    if (options.fix === true) {
      env.APPLY_FIXES = "all";
    }
    if (options.filesonly === true) {
      env.SKIP_CLI_LINT_MODES = "project";
    }
    if (options.debug === true) {
      env.LOG_LEVEL = "DEBUG";
    }
    if (options.json === true) {
      env.JSON_REPORTER = "true";
    }
    if (options.sarif === true) {
      env.SARIF_REPORTER = "true";
    }
    if (options.linter) {
      env.NATIVE_LINTERS = options.linter.toUpperCase();
    }
    if (options.trustRepoCommands === true) {
      env.NATIVE_TRUST_REPO_COMMANDS = "true";
    }
    // Files given as arguments (pre-commit hooks), relative to the workspace
    if (
      !this.isLinterManagement(options) &&
      options.checkPlugin !== true &&
      options.prerun !== true &&
      (options._ || []).length > 0
    ) {
      env.MEGALINTER_FILES_TO_LINT = options._.map(String).join(",");
    }
    for (const rawEntry of expandEnvEntries(options.env || [])) {
      // Same quoting as with Docker, where a shell removes it: "'KEY=VALUE1,VALUE2'"
      const entry = String(rawEntry).replace(/^(['"])(.*)\1$/s, "$2");
      const separator = entry.indexOf("=");
      if (separator > 0) {
        env[entry.slice(0, separator)] = entry.slice(separator + 1);
      }
    }
    // NATIVE_TRUST_REPO_COMMANDS is only honored from the environment or --trust-repo-commands
    return env;
  }

  buildArguments(options) {
    const workspace = path.resolve(options.path || ".");
    const common = ["--input", workspace];
    if (options.runtimes) {
      common.push("--runtimes", options.runtimes);
    }
    const keys = (options._ || []).map(String);
    // These commands work on the native install folder, not on a workspace
    if (options.uninstallLinters === true) {
      return ["uninstall-linters", ...keys];
    }
    if (options.listLinters === true) {
      return ["list-linters", ...(options.json === true ? ["--json"] : [])];
    }
    if (options.doctor === true) {
      return ["doctor"];
    }
    if (options.checkPlugin === true) {
      return [
        "check-plugin",
        ...keys,
        ...(options.json === true ? ["--json"] : []),
      ];
    }
    if (options.pruneCache === true) {
      return ["cache", "prune"];
    }
    if (options.installHooks === true) {
      return [
        "install-hooks",
        ...keys,
        ...(options.force === true ? ["--force"] : []),
        ...common,
      ];
    }
    for (const [key, command] of [
      ["uninstallHooks", "uninstall-hooks"],
      ["approveRepo", "approve-repo"],
      ["revokeRepo", "revoke-repo"],
    ]) {
      if (options[key] === true) {
        return [command, "--input", workspace];
      }
    }
    if (storesAlwaysApproval(options)) {
      return ["always-approve-repo", "--input", workspace];
    }
    if (options.installLinters === true) {
      return [
        "install-linters",
        ...keys,
        ...(options.all === true ? ["--all"] : []),
        ...common,
      ];
    }
    if (options.nativeSetup === true) {
      return [
        "setup",
        ...(keys.length > 0 ? ["--linters", keys.join(",")] : []),
        ...(keys.length > 0 && options.nativeSetupReplace === true
          ? ["--replace"]
          : []),
        ...common,
      ];
    }
    if (options.alwaysApproveRepo === true) {
      common.push("--always-approve-repo");
    }
    if (options.prerun === true) {
      return ["prerun", ...common];
    }
    return [
      "run",
      ...common,
      ...(options.trustRepoCommands === true ? ["--trust-repo-commands"] : []),
    ];
  }

  // NATIVE_VERSION of the repository: an exact version, so that all its contributors run the
  // same one
  readPinnedVersion(workspace) {
    const configFile = CONFIG_FILE_NAMES.map((name) =>
      path.join(workspace, name),
    ).find((file) => fs.existsSync(file));
    if (!configFile) {
      return null;
    }
    const text = fs.readFileSync(configFile, "utf8");
    let content;
    try {
      content = yamlLoad(text);
    } catch (error) {
      if (/^\s*["']?NATIVE_VERSION\b/m.test(text)) {
        throw new Error(
          `Unable to read NATIVE_VERSION in ${configFile}: ${error.message}`,
          { cause: error },
        );
      }
      return null; // Reported by the engine
    }
    const version = content?.NATIVE_VERSION;
    if (version === undefined || version === null) {
      return null;
    }
    if (typeof version !== "string" || !PINNED_VERSION_REGEX.test(version)) {
      throw new Error(
        `Invalid NATIVE_VERSION in ${configFile}: ${version}. Use an exact version, for example NATIVE_VERSION: "10.3.0"`,
      );
    }
    return version;
  }

  // Checked before the engine is started: installing it runs none of its code
  assertGuardedEngine(version) {
    const venv = path.join(this.home, "core", version, "venv");
    const libraries = [path.join(venv, "Lib")];
    const posixLibraries = path.join(venv, "lib");
    if (fs.existsSync(posixLibraries)) {
      for (const name of fs.readdirSync(posixLibraries)) {
        libraries.push(path.join(posixLibraries, name));
      }
    }
    const guarded = libraries.some((library) =>
      fs.existsSync(
        path.join(library, "site-packages", ...GUARDED_ENGINE_FILE),
      ),
    );
    if (!guarded) {
      throw new Error(
        `NATIVE_VERSION ${version} of this repository is too old: it does not protect your machine from the configuration of a repository. Update it, or pass --release ${version} if you trust this repository`,
      );
    }
  }

  async fetchJson(url) {
    const response = await this.fetchFn(url, {
      headers: { "User-Agent": "mega-linter-runner" },
    });
    if (!response.ok) {
      throw new Error(`Unable to fetch ${url}: HTTP ${response.status}`);
    }
    return response.json();
  }

  // Without --release: the latest release, or the latest beta when the runner is itself a beta,
  // so that both always know the same options
  wantedRelease(release) {
    if (release) {
      return release === "stable" ? "latest" : release;
    }
    return this.runnerVersion.includes("-") ? "beta" : "latest";
  }

  // beta: latest pre-release | latest, stable: latest release | exact version
  async resolveVersion(release) {
    const project = await this.fetchJson(`${PYPI_PROJECT_URL}/json`);
    const versions = Object.keys(project.releases).filter(
      (version) => project.releases[version].length > 0,
    );
    const uploaded = (version) =>
      Date.parse(project.releases[version][0].upload_time_iso_8601);
    const wanted = this.wantedRelease(release);
    const stable = versions
      .filter((version) => !isPreRelease(version))
      .sort(compareReleases);
    if (wanted === "beta") {
      const betas = versions.filter(isPreRelease);
      if (betas.length === 0) {
        throw new Error("No MegaLinter native beta has been published yet");
      }
      return betas.sort((a, b) => uploaded(b) - uploaded(a))[0];
    }
    if (versions.includes(wanted)) {
      return wanted;
    }
    if (stable.length === 0) {
      throw new Error(
        "No MegaLinter release with native mode has been published yet. Use --release beta (or an exact beta version).",
      );
    }
    if (wanted === "latest") {
      const usable = stable.filter((version) =>
        project.releases[version].some((file) => !file.yanked),
      );
      if (usable.length > 0) {
        return usable[0];
      }
    }
    throw new Error(
      `MegaLinter ${wanted} not found on PyPI. Available stable versions: ${stable.join(", ")}`,
    );
  }

  // The current folder is the analyzed repository: always call Python with -I, which imports
  // nothing from it, and uv with --no-config, which ignores its configuration
  run_(command, args) {
    const result = this.spawnSyncFn(command, args, {
      stdio: "pipe",
      windowsHide: true,
      encoding: "utf8",
      // uv searches Python in PATH
      env: safePathEnvironment(),
    });
    if (result.status !== 0) {
      const output = `${result.stdout || ""}${result.stderr || ""}`;
      const help = CERTIFICATE_ERROR_REGEX.test(output)
        ? `\n${CERTIFICATE_ERROR_HELP}`
        : "";
      throw new Error(
        `${command} ${args.join(" ")} failed (${result.status}):\n${output}${help}`,
      );
    }
    return result;
  }

  binDir(venv) {
    return path.join(venv, process.platform === "win32" ? "Scripts" : "bin");
  }

  pythonOf(venv) {
    return path.join(
      this.binDir(venv),
      process.platform === "win32" ? "python.exe" : "python",
    );
  }

  async findUv(workspace) {
    try {
      return await this.whichFn("uv", workspace);
    } catch {
      const hint = UV_INSTALL_HELP[process.platform] || UV_INSTALL_HELP.linux;
      throw new Error(
        `uv is required to run MegaLinter without Docker. Install it with: ${hint}`,
      );
    }
  }

  ensureVerifier(uv) {
    const lockHash = crypto
      .createHash("sha256")
      .update(fs.readFileSync(VERIFIER_LOCK))
      .digest("hex")
      .slice(0, 12);
    const venv = path.join(this.home, "tools", `verifier-${lockHash}`);
    const marker = path.join(venv, ".ok");
    if (!fs.existsSync(marker)) {
      fs.rmSync(venv, { recursive: true, force: true });
      this.run_(uv, [
        "venv",
        venv,
        "--no-config",
        "--python",
        `>=3.10,${PYTHON_MAXIMUM}`,
      ]);
      this.run_(uv, [
        "pip",
        "install",
        "--no-config",
        "--python",
        this.pythonOf(venv),
        "--require-hashes",
        "--no-deps",
        "--only-binary",
        ":all:",
        "-r",
        VERIFIER_LOCK,
      ]);
      fs.writeFileSync(marker, lockHash);
    }
    return this.pythonOf(venv);
  }

  async download(url, destination, expectedSha256) {
    if (new URL(url).protocol !== "https:") {
      throw new Error(`Refusing to download from a non-HTTPS URL: ${url}`);
    }
    const response = await this.fetchFn(url, {
      headers: { "User-Agent": "mega-linter-runner" },
    });
    if (!response.ok) {
      throw new Error(`Unable to download ${url}: HTTP ${response.status}`);
    }
    const content = Buffer.from(await response.arrayBuffer());
    const sha256 = crypto.createHash("sha256").update(content).digest("hex");
    if (sha256 !== expectedSha256) {
      throw new Error(
        `sha256 mismatch for ${url}: expected ${expectedSha256}, got ${sha256}`,
      );
    }
    fs.writeFileSync(destination, content);
  }

  // The PyPI attestation must come from the release workflow of this repository
  async fetchAttestation(version, filename, wheelPath) {
    const provenance = await this.fetchJson(
      `${PYPI_INTEGRITY_URL}/${version}/${filename}/provenance`,
    );
    const bundle = (provenance.attestation_bundles || []).find(
      (candidate) =>
        candidate.publisher &&
        candidate.publisher.kind === "GitHub" &&
        candidate.publisher.repository === PUBLISHER_REPOSITORY &&
        candidate.publisher.workflow === PUBLISHER_WORKFLOW &&
        (candidate.attestations || []).length > 0,
    );
    if (!bundle) {
      throw new Error(
        `${filename} has no attestation from ${PUBLISHER_REPOSITORY} (${PUBLISHER_WORKFLOW}): refusing to install it`,
      );
    }
    fs.writeFileSync(
      `${wheelPath}.publish.attestation`,
      JSON.stringify(bundle.attestations[0]),
    );
  }

  // MegaLinter versions installed in MEGALINTER_HOME (each one verified when installed)
  installedCoreVersions() {
    const coreRoot = path.join(this.home, "core");
    if (!fs.existsSync(coreRoot)) {
      return [];
    }
    return fs
      .readdirSync(coreRoot)
      .filter((version) => fs.existsSync(path.join(coreRoot, version, ".ok")));
  }

  latestCheckPath(wanted) {
    return path.join(this.home, "core", MOVING_RELEASES[wanted].checkFile);
  }

  // The latest version found less than an hour ago, if it is installed
  rememberedLatest(wanted, installed) {
    let check;
    try {
      check = JSON.parse(fs.readFileSync(this.latestCheckPath(wanted), "utf8"));
    } catch {
      return null;
    }
    const age = this.nowFn() - check.checkedAt;
    if (
      typeof check.version === "string" &&
      typeof check.checkedAt === "number" &&
      age >= 0 &&
      age < LATEST_CHECK_INTERVAL_MS &&
      installed.includes(check.version)
    ) {
      return check.version;
    }
    return null;
  }

  rememberLatest(wanted, version) {
    try {
      fs.mkdirSync(path.join(this.home, "core"), {
        recursive: true,
        mode: 0o700,
      });
      fs.writeFileSync(
        this.latestCheckPath(wanted),
        JSON.stringify({ version, checkedAt: this.nowFn() }),
      );
    } catch {
      // Not remembered: PyPI is asked again on the next run
    }
  }

  // An exact version already installed needs no network access (pre-commit hooks pinned to
  // a release). For beta and latest, PyPI is asked for the latest one (at most once an hour when
  // it is installed), and when it can not be reached the most recent installed one keeps working
  // offline
  async resolveCoreVersion(release) {
    const wanted = this.wantedRelease(release);
    const installed = this.installedCoreVersions();
    const moving = MOVING_RELEASES[wanted];
    if (!moving) {
      return installed.includes(wanted) ? wanted : this.resolveVersion(wanted);
    }
    const remembered = this.rememberedLatest(wanted, installed);
    if (remembered !== null) {
      return remembered;
    }
    try {
      const version = await this.resolveVersion(wanted);
      this.rememberLatest(wanted, version);
      return version;
    } catch (error) {
      const usable = installed.filter(moving.matches).sort(compareReleases);
      if (usable.length === 0) {
        throw error;
      }
      console.warn(
        `Unable to check the latest MegaLinter version on PyPI (${error.message}): using the installed ${usable[0]}`,
      );
      return usable[0];
    }
  }

  isStaleLock(lockPath) {
    try {
      const age = Date.now() - fs.statSync(lockPath).mtimeMs;
      if (age > INSTALL_LOCK_MAX_AGE_MS) {
        return true;
      }
      const owner = Number(fs.readFileSync(lockPath, "utf8"));
      // Still empty: its owner is writing it
      if (!Number.isInteger(owner) || owner <= 0) {
        return false;
      }
      process.kill(owner, 0);
      return false;
    } catch (error) {
      // No such process. The other errors mean that the lock is already released, or that
      // its owner belongs to another user
      return error.code === "ESRCH";
    }
  }

  releaseInstallLock(lockPath) {
    try {
      // Another run can have replaced a lock that lasted too long
      if (fs.readFileSync(lockPath, "utf8") === String(process.pid)) {
        fs.rmSync(lockPath, { force: true });
      }
    } catch {
      // The installation is done: a lock that can not be deleted (antivirus) must not make
      // it fail, and is stale as soon as this process stops
    }
  }

  // Two runs started together (terminals, editor, git hook) would delete the folder the
  // other one is installing into
  async withInstallLock(install) {
    fs.mkdirSync(this.home, { recursive: true, mode: 0o700 });
    const lockPath = path.join(this.home, INSTALL_LOCK_FILE);
    let waiting = false;
    let refusals = 0;
    for (;;) {
      try {
        fs.writeFileSync(lockPath, String(process.pid), { flag: "wx" });
        break;
      } catch (error) {
        // Windows answers EPERM or EBUSY for a moment while the file is being deleted. It is
        // also the answer for a folder that can not be written
        const beingDeleted =
          ["EPERM", "EBUSY"].includes(error.code) && refusals++ < 20;
        if (error.code !== "EEXIST" && !beingDeleted) {
          throw error;
        }
      }
      if (this.isStaleLock(lockPath)) {
        // Then wait before taking it: another run which has just found the same stale lock
        // would delete the new one
        fs.rmSync(lockPath, { force: true });
      } else if (!waiting) {
        // Not in the standard output, which can be read as JSON (--list-linters --json)
        console.warn(
          `Another mega-linter-runner is installing MegaLinter: waiting for its end (${lockPath}) ...`,
        );
        waiting = true;
      }
      await new Promise((resolve) => setTimeout(resolve, INSTALL_POLL_MS));
    }
    try {
      return await install();
    } finally {
      this.releaseInstallLock(lockPath);
    }
  }

  async ensureCore(release, uv) {
    const version = await this.resolveCoreVersion(release);
    const coreDir = path.join(this.home, "core", version);
    const venv = path.join(coreDir, "venv");
    const marker = path.join(coreDir, ".ok");
    if (!fs.existsSync(marker)) {
      await this.withInstallLock(async () => {
        // Installed by the other run while this one was waiting
        if (!fs.existsSync(marker)) {
          await this.installCore(version, uv, { coreDir, venv, marker });
        }
      });
    }
    return this.pythonOf(venv);
  }

  async installCore(version, uv, { coreDir, venv, marker }) {
    console.warn(`Installing MegaLinter ${version} in ${coreDir} ...`);
    fs.rmSync(coreDir, { recursive: true, force: true });
    fs.mkdirSync(coreDir, { recursive: true, mode: 0o700 });
    const metadata = await this.fetchJson(
      `${PYPI_PROJECT_URL}/${version}/json`,
    );
    const wheel = metadata.urls.find(
      (file) => file.packagetype === "bdist_wheel",
    );
    if (!wheel) {
      throw new Error(`MegaLinter ${version} has no wheel on PyPI`);
    }
    const wheelPath = path.join(coreDir, wheel.filename);
    await this.download(wheel.url, wheelPath, wheel.digests.sha256);
    await this.fetchAttestation(version, wheel.filename, wheelPath);
    const verifierPython = this.ensureVerifier(uv);
    this.run_(verifierPython, [
      "-I",
      "-m",
      "pypi_attestations",
      "verify",
      "attestation",
      "--identity",
      PUBLISHER_IDENTITY,
      wheelPath,
    ]);
    const lockPath = path.join(coreDir, "core-requirements.lock");
    this.run_(verifierPython, [
      "-I",
      "-c",
      "import sys, zipfile; open(sys.argv[2], 'wb').write(zipfile.ZipFile(sys.argv[1]).read('megalinter/_core-requirements.lock'))",
      wheelPath,
      lockPath,
    ]);
    this.run_(uv, [
      "venv",
      venv,
      "--no-config",
      "--python",
      `>=3.12,${PYTHON_MAXIMUM}`,
    ]);
    const python = this.pythonOf(venv);
    this.run_(uv, [
      "pip",
      "install",
      "--no-config",
      "--python",
      python,
      "--require-hashes",
      "--no-deps",
      "--only-binary",
      ":all:",
      "-r",
      lockPath,
    ]);
    this.run_(uv, [
      "pip",
      "install",
      "--no-config",
      "--python",
      python,
      "--no-deps",
      wheelPath,
    ]);
    fs.writeFileSync(marker, wheel.digests.sha256);
  }

  async run(options) {
    this.assertSupportedOptions(options);
    this.assertSupportedPlatform();
    const workspace = path.resolve(options.path || ".");
    const pinned = options.release ? null : this.readPinnedVersion(workspace);
    const uv = await this.findUv(workspace);
    const python = await this.ensureCore(options.release || pinned, uv);
    if (pinned) {
      this.assertGuardedEngine(pinned);
    }
    const env = this.buildEnvironment(options);
    const args = [
      // Like the git hooks: PYTHONPATH can name folders of the repository
      "-I",
      // PYTHONUTF8 is ignored with -I
      ...(env.PYTHONUTF8 === "1" ? ["-X", "utf8"] : []),
      "-m",
      "megalinter.cli",
      ...this.buildArguments(options),
    ];
    const timeoutSeconds = Number(options.timeout);
    const result = this.spawnSyncFn(python, args, {
      stdio: "inherit",
      windowsHide: true,
      env,
      ...(timeoutSeconds > 0 ? { timeout: timeoutSeconds * 1000 } : {}),
    });
    if (result.error && result.error.code === "ETIMEDOUT") {
      return { status: 124 };
    }
    return { status: result.status === null ? 1 : result.status };
  }
}
