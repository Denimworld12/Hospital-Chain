// node --test: the install commands the Join codes page shows under a new code (installCommands.js), one per
// system: native first (deploy/install/install-native.*), Docker (install.*) as the alternative, each for this
// hub's address and release.

import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { RAW, SYSTEMS, installCommands } from "./installCommands.js";

const repo = fileURLToPath(new URL("../..", import.meta.url));
const c = installCommands({ hub: "100.101.1.99:8100", version: "v1.2.0" });
const base = `${RAW}/v1.2.0/deploy/install`;

test("each system gets its own native command, for this hub and its release", () => {
  assert.deepEqual(SYSTEMS.map((s) => s.id), ["macos", "linux", "windows"]);
  assert.equal(c.native.macos, `curl -fsSL ${base}/install-native.sh | MEDCHAIN_HUB=100.101.1.99:8100 bash`);
  assert.equal(c.native.linux, c.native.macos);
  assert.equal(c.native.windows, `$env:MEDCHAIN_HUB = "100.101.1.99:8100"; irm ${base}/install-native.ps1 | iex`);
});

test("the Docker installers stay the alternative", () => {
  assert.equal(c.docker.macos, `curl -fsSL ${base}/install.sh | MEDCHAIN_HUB=100.101.1.99:8100 bash`);
  assert.equal(c.docker.windows, `$env:MEDCHAIN_HUB = "100.101.1.99:8100"; irm ${base}/install.ps1 | iex`);
});

test("every script a command names exists in the repository", () => {
  for (const kind of [c.native, c.docker]) {
    for (const command of Object.values(kind)) {
      const script = command.match(/deploy\/install\/([\w.-]+)/)[1];
      assert.ok(existsSync(`${repo}/deploy/install/${script}`), script);
    }
  }
});

test("a hub that does not know its address says so in the command instead of guessing", () => {
  const unknown = installCommands({ hub: null, version: "v1.2.0" });
  assert.match(unknown.native.macos, /MEDCHAIN_HUB=<the hub address: set HUB_ADDRESS> bash$/);
  assert.equal(unknown.known, false);
  assert.equal(c.known, true);
  // no apostrophe in the placeholder: pasted by hand, it would leave a shell waiting at a quote> prompt (#71)
  for (const cmd of [...Object.values(unknown.native), ...Object.values(unknown.docker)]) {
    assert.doesNotMatch(cmd, /'/, cmd);
  }
});
