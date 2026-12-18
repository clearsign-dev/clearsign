// Exercise the comparison against copies of the real standalone page.
// Keep the local compiler output unchanged for every case.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const page = readFileSync(new URL("../../app/dist/clearsign.html", import.meta.url), "utf8");
const script = fileURLToPath(new URL("./check-review-hosts.mjs", import.meta.url));
const payload = page.match(/^const WASM_BASE64 = "([A-Za-z0-9+/=]+)";$/m);
assert.ok(payload);

for (const [label, edited, error] of [
  ["absent", page.replace(payload[0], ""), /Expected one embedded reviewer/],
  ["duplicated", page + "\n" + payload[0], /Expected one embedded reviewer/],
  ["replaced", page.replace(payload[1], "AGFzbQEAAAA="), /does not contain the compiled reviewer/],
  ["bad encoding", page.replace(payload[1], "YQ="), /Invalid payload encoding/],
  ["different adapter", page.replace("BigInt(chainId || 0)", "1n"), /Browser backend differs/],
]) {
  test("standalone comparison refuses page variant — " + label, t => {
    assert.ok(edited !== page);
    const dir = mkdtempSync(join(tmpdir(), "standalone check "));
    t.after(() => rmSync(dir, { recursive: true, force: true }));
    const file = join(dir, "review.html");
    writeFileSync(file, edited);
    const result = spawnSync(process.execPath, [script, file], { encoding: "utf8" });
    assert.equal(result.status, 1);
    assert.match(result.stderr, error);
  });
}
