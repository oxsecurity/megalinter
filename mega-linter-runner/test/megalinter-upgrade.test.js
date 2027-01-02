import assert from "assert";
import { DEFAULT_RELEASE } from "../lib/config.js";
import { MegaLinterUpgrader } from "../lib/upgrade.js";

describe("Upgrade config", function () {
  const upgrader = new MegaLinterUpgrader();
  let i = 0;
  for (const item of upgrader.replacements) {
    i++;
    it("(" + i + ") " + String(item.regex), () => {
      const replaceRes = item.test.replace(item.regex, item.replacement);
      assert(
        replaceRes === item.testRes,
        `${replaceRes} should be ${item.testRes}`,
      );
    });
  }

  function upgrade(text) {
    return upgrader.replacements.reduce(
      (result, item) => result.replace(item.regex, item.replacement),
      text,
    );
  }

  it("keeps what follows the version on the line", () => {
    for (const version of ["v8.1.0", "v9", "v9.4.0", "v10", "v10.2.0"]) {
      for (const [before, after] of [
        ["image 'ghcr.io/oxsecurity/megalinter:", "'"],
        ['image: "ghcr.io/oxsecurity/megalinter-python:', '" # comment'],
        ["docker run ghcr.io/oxsecurity/megalinter:", " && echo done"],
        ["uses: oxsecurity/megalinter@", " # zizmor: ignore[unpinned-uses]"],
        ["uses: oxsecurity/megalinter/flavors/python@", " # comment"],
      ]) {
        assert.strictEqual(
          upgrade(`${before}${version}${after}`),
          `${before}${DEFAULT_RELEASE}${after}`,
        );
      }
    }
  });

  it("upgrades every flavor and standalone linter image", () => {
    for (const version of ["v9.4.0", "v10", "v10.2.0"]) {
      for (const reference of [
        "oxsecurity/megalinter/flavors/c_cpp@",
        "ghcr.io/oxsecurity/megalinter-ci_light:",
        "ghcr.io/oxsecurity/megalinter-only-python_ruff:",
      ]) {
        assert.strictEqual(
          upgrade(`${reference}${version}`),
          `${reference}${DEFAULT_RELEASE}`,
        );
      }
    }
  });

  it("removes the digest of the previous version", () => {
    for (const version of ["v10", "v10.2.0"]) {
      assert.strictEqual(
        upgrade(
          `image: "ghcr.io/oxsecurity/megalinter:${version}@sha256:0a1b2c"`,
        ),
        `image: "ghcr.io/oxsecurity/megalinter:${DEFAULT_RELEASE}"`,
      );
    }
  });

  it("changes nothing in an upgraded file", () => {
    const text = `uses: oxsecurity/megalinter/flavors/c_cpp@${DEFAULT_RELEASE} # comment`;
    assert.strictEqual(upgrade(text), text);
  });
});
