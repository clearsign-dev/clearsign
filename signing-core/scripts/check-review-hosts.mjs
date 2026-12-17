// Run after building clearsign-native and clearsign-wasm in release mode.
// Agreement tests packaging and ABI consistency. Both hosts use the same decoder.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";

const root = fileURLToPath(new URL("../", import.meta.url));
const corpus = join(root, "bench/corpus/safe");
const wasm = readFileSync(join(root, "target/wasm32-unknown-unknown/release/clearsign_wasm.wasm"));
const digest = bytes => createHash("sha256").update(bytes).digest("hex");
const compiled = new WebAssembly.Module(wasm);
assert.deepEqual(WebAssembly.Module.imports(compiled), []);
const { memory, cs_alloc, cs_review, cs_free } = new WebAssembly.Instance(compiled).exports;
const utf8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

function wasmReply(record, chain, version) {
  const bytes = Buffer.from(record);
  const ptr = cs_alloc(bytes.length);
  assert.ok(ptr);
  try {
    new Uint8Array(memory.buffer, ptr, bytes.length).set(bytes);
    const p = cs_review(ptr, bytes.length, BigInt(chain), version);
    assert.ok(p);
    const n = new DataView(memory.buffer, p, 4).getUint32(0, true);
    assert.ok(n > 0 && n <= 4 * 1024 * 1024);
    try {
      return Buffer.from(new Uint8Array(memory.buffer, p + 4, n));
    } finally {
      cs_free(p, 4 + n);
    }
  } finally {
    cs_free(ptr, bytes.length);
  }
}

function compare(lines, chain, version) {
  const native = execFileSync("python3", [
    "-ISB", join(root, "scripts/native_review_hashes.py"), String(chain), String(version),
  ], { input: lines.join("\n") + "\n", encoding: "utf8", maxBuffer: 8 * 1024 * 1024 });
  const hashes = native.trimEnd().split(/\r?\n/);
  assert.equal(hashes.length, lines.length);
  return lines.map((line, i) => {
    const bytes = wasmReply(line, chain, version);
    assert.equal(digest(bytes), hashes[i], `chain ${chain}, domain ${version}, row ${i + 1}`);
    return JSON.parse(utf8.decode(bytes));
  });
}

// Check both domain families. Wrong explicit versions and unsupported integers
// must not fall back to automatic review of an otherwise valid record.
for (const [file, expected] of [
  ["clearsign-cli/tests/fixtures/bybit-safe-tx.json", 1],
  ["clearsign-api/examples/safe-250.json", 3],
]) {
  const line = readFileSync(join(root, "crates", file), "utf8").replace(/[\n\r]/g, " ");
  const [automatic] = compare([line], 1, 0);
  const [explicit] = compare([line], 1, expected);
  for (const reply of [automatic, explicit]) {
    assert.equal(reply.ok, true);
    assert.equal(reply.hashConfirmed, true);
    assert.equal(reply.chainBound, expected === 3);
    assert.equal(reply.hash, automatic.hash);
  }
  const [wrong] = compare([line], 1, expected === 3 ? 1 : 3);
  assert.equal(wrong.ok, false);
  for (const invalid of [2, 4, 0xffffffff]) {
    const [reply] = compare([line], 1, invalid);
    assert.deepEqual(reply, {
      apiVersion: 1, ok: false, severity: "refused",
      message: "Safe domain version must be 0, 1 or 3",
    });
  }
}

const { chains } = JSON.parse(readFileSync(join(root, "bench/results/safe.json"), "utf8"));
const expected = new Map(chains.map(row => [row.chain_id, row.auto_domain_agree]));
assert.ok(expected.size > 0 && expected.size === chains.length);
let count = 0;
for (const file of readdirSync(corpus).filter(f => f.endsWith(".jsonl.gz")).sort()) {
  const chain = Number(file.split("-")[0]);
  assert.ok(Number.isSafeInteger(chain) && chain > 0);
  const lines = utf8.decode(gunzipSync(readFileSync(join(corpus, file)))).split("\n").filter(Boolean);
  if (!lines.length) continue;
  assert.equal(lines.length, expected.get(chain), file);
  expected.delete(chain);
  const replies = compare(lines, chain, 0);
  replies.forEach((reply, i) => {
    const record = JSON.parse(lines[i]);
    assert.equal(reply.ok, true, `${file}, row ${i + 1}`);
    assert.equal(reply.hashConfirmed, true);
    assert.equal(reply.hash, record.safeTxHash.toLowerCase());
  });
  count += lines.length;
}
assert.equal(expected.size, 0, "Expected Safe chains are missing from the replay");
console.log("Reviewer SHA-256", digest(wasm));
console.log(`Identical native and Wasm replies for ${count} Safe records on ${chains.length} chains and 12 domain checks.`);
