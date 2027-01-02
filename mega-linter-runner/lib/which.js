// Find the executables started by the runner in PATH, never in the analyzed repository:
// Windows searches the current folder before PATH when it is given a bare name
import { accessSync, constants, existsSync, realpathSync, statSync } from "fs";
import * as os from "os";
import * as path from "path";

const IS_WINDOWS = process.platform === "win32";
// What can be started without a shell: not the .cmd and .bat files of PATHEXT
const EXTENSIONS = IS_WINDOWS ? [".com", ".exe"] : [""];

function realPath(folder) {
  try {
    return realpathSync(folder);
  } catch {
    return path.resolve(folder);
  }
}

function isInside(folder, parent) {
  const relative = path.relative(parent, folder);
  return (
    relative !== ".." &&
    !relative.startsWith(`..${path.sep}`) &&
    !path.isAbsolute(relative)
  );
}

function isExecutable(file) {
  try {
    accessSync(file, IS_WINDOWS ? constants.F_OK : constants.X_OK);
    // stat can not read the application aliases of Windows
    return IS_WINDOWS || statSync(file).isFile();
  } catch {
    return false;
  }
}

// Without the entries depending on the current folder, nor the node_modules/.bin that npx and
// npm add for the current repository: nobody chose them
function pathDirectories() {
  return (process.env.PATH || "")
    .split(path.delimiter)
    .map((entry) => (IS_WINDOWS ? entry.replaceAll('"', "") : entry))
    .filter(
      (entry) =>
        path.isAbsolute(entry) &&
        !entry.split(/[\\/]/).includes("node_modules"),
    );
}

// The runner can be started from a subfolder of the repository, or analyze only this one
function repositoryRoot(folder) {
  let parent = folder;
  while (!existsSync(path.join(parent, ".git"))) {
    if (path.dirname(parent) === parent) {
      return folder;
    }
    parent = path.dirname(parent);
  }
  return parent;
}

// The programs of the user are also in the home folder: run from there, it is not a repository
function isAnalyzedRepository(folder) {
  try {
    return !isInside(realPath(os.homedir()), folder);
  } catch {
    return true; // User without home folder (container)
  }
}

// Absolute path of a command. One found inside the analyzed repository (activated virtual
// environment...) is used only when there is no other
export function which(command, workspace = ".") {
  const repositories = [".", workspace]
    .map(realPath)
    .flatMap((folder) => [folder, repositoryRoot(folder)])
    .filter(isAnalyzedRepository);
  let insideRepository = null;
  for (const directory of pathDirectories()) {
    for (const extension of EXTENSIONS) {
      const candidate = path.join(directory, command + extension);
      if (!isExecutable(candidate)) {
        continue;
      }
      const folder = realPath(directory);
      if (!repositories.some((repository) => isInside(folder, repository))) {
        return candidate;
      }
      insideRepository ??= candidate;
    }
  }
  if (insideRepository) {
    return insideRepository;
  }
  throw new Error(`Command not found in PATH: ${command}`);
}

// Environment of a program that searches other ones in PATH
export function safePathEnvironment() {
  const env = { ...process.env };
  for (const name of Object.keys(env)) {
    if (name === "PATH" || (IS_WINDOWS && name.toUpperCase() === "PATH")) {
      env[name] = pathDirectories().join(path.delimiter);
    }
  }
  return env;
}
