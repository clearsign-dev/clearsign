// Run after app/build.sh. Reads only the checked-in corpus and the local release module.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
const root = fileURLToPath(new URL("../", import.meta.url));
const corpus = join(root, "bench/corpus/safe");
const wasm = readFileSync(
  join(root, "target/wasm32-unknown-unknown/release/clearsign_wasm.wasm"),
);
const { instance } = await WebAssembly.instantiate(wasm);
const e = instance.exports;
function check(command, a, b, chain) {
  const buf = [];
  function send(text) {
    const bytes = Buffer.from(text);
    const p = e.cs_alloc(bytes.length);
    assert.ok(p);
    new Uint8Array(e.memory.buffer, p, bytes.length).set(bytes);
    buf.push([p, bytes.length]);
    return [p, bytes.length];
  }
  try {
    const p =
      command === "payments"
        ? e.cs_payments(...send(a), ...send(b))
        : e.cs_compare(...send(a), ...send(b), BigInt(chain), 0);
    assert.ok(p);
    const len = new DataView(e.memory.buffer, p, 4).getUint32(0, true);
    buf.push([p, len + 4]);
    return JSON.parse(
      new TextDecoder("utf8", { fatal: true }).decode(
        new Uint8Array(e.memory.buffer, p + 4, len),
      ),
    );
  } finally {
    for (const b of buf) e.cs_free(...b);
  }
}
// Independently extract only exact, positive transfers. This oracle is for known fixture tests.
// Every original record is passed unchanged, including its claimed hash, to the Rust reader.
function transfer(token, hex) {
  if (!/^a9059cbb0{24}[0-9a-f]{104}$/.test(hex)) return null;
  const recipient = "0x" + hex.slice(32, 72);
  const amount = BigInt("0x" + hex.slice(72)).toString();
  if (amount === "0" || /^0x0{40}$/.test(recipient) || /^0x0{40}$/.test(token))
    return null;
  return { token, recipient, amount };
}
function extract(tx) {
  const data = (tx.data || "").toLowerCase().slice(2);
  if (+tx.operation === 0) {
    const row = transfer(tx.to, data);
    return row ? [row] : [];
  }
  if (+tx.operation !== 1 || !data.startsWith("8d80ff0a") || data.length < 136)
    return [];
  if (BigInt("0x" + data.slice(8, 72)) !== 32n) return [];
  const n = Number(BigInt("0x" + data.slice(72, 136)));
  if (
    !n ||
    n % 153 !== 0 ||
    n > 153 * 32 ||
    data.length !== 136 + Math.ceil(n / 32) * 64 ||
    !/^0*$/.test(data.slice(136 + n * 2))
  )
    return [];
  const list = [];
  for (let pos = 136; pos < 136 + 2 * n; pos += 306) {
    const raw = data.slice(pos, pos + 306);
    if (!/^00[0-9a-f]{40}0{126}44/.test(raw)) return [];
    const row = transfer("0x" + raw.slice(2, 42), raw.slice(170));
    if (!row) return [];
    list.push(row);
  }
  return list;
}
const template = JSON.parse(
  readFileSync(join(root, "crates/clearsign-api/examples/payments.json")),
);
const tally = {
  records: 0,
  pair: 0,
  direct: 0,
  batch: 0,
  rows: 0,
  amountTests: 0,
  recipientTests: 0,
  refused: 0,
  chains: 0,
  supportedChains: 0,
};
const networks = [],
  refusals = {};
const thresholds = {};
for (const f of readdirSync(corpus)
  .sort()
  .filter((f) => f.endsWith(".jsonl.gz"))) {
  const chainId = Number(f.split("-")[0]);
  const net = {
    chainId,
    network: f.split("-")[1].split(".")[0],
    records: 0,
    pair: 0,
    direct: 0,
    batch: 0,
    rows: 0,
    refused: 0,
  };
  const records = gunzipSync(readFileSync(join(corpus, f)))
    .toString("utf8")
    .trim()
    .split("\n")
    .filter(Boolean);
  if (!records.length) continue;
  ++tally.chains;
  for (const raw of records) {
    const tx = JSON.parse(raw);
    const group = tx._threshold >= 2 ? "multisig" : "other";
    const summary = (thresholds[group] ??= {
      records: 0,
      accepted: 0,
      direct: 0,
      batch: 0,
      rows: 0,
      safes: {},
      batchSafes: {},
    });
    summary.records++;
    const pair = check("compare", raw, raw, chainId);
    net.records++;
    tally.records++;
    assert.ok(pair.ok, "a corpus record failed its self-comparison");
    assert.deepEqual(pair.changes, []);
    assert.equal(pair.candidate.hash, tx.safeTxHash.toLowerCase());
    assert.equal(pair.reference.hash, pair.candidate.hash);
    net.pair++;
    tally.pair++;
    const rows = extract(tx);
    const list = rows.length
      ? {
          chainId,
          safe: tx.safe,
          nonce: String(tx.nonce),
          executor: +tx.operation === 0 ? "direct" : tx.to,
          payments: rows,
        }
      : { ...template, chainId };
    const result = check("payments", JSON.stringify(list), raw);
    if (!result.ok) {
      assert.equal(result.severity, "refused");
      assert.equal(result.changes, undefined);
      const reason = result.message;
      refusals[reason] = (refusals[reason] || 0) + 1;
      net.refused++;
      tally.refused++;
      continue;
    }
    assert.ok(rows.length);
    assert.equal(result.candidate.severity, "blind");
    assert.equal(result.candidate.hash, tx.safeTxHash.toLowerCase());
    assert.deepEqual(result.changes, []);
    assert.equal(result.payments.length, rows.length);
    const key = +tx.operation === 0 ? "direct" : "batch";
    const identity = chainId + "-" + tx.safe.toLowerCase();
    summary.accepted++;
    summary[key]++;
    summary.rows += rows.length;
    summary.safes[identity] = (summary.safes[identity] || 0) + 1;
    if (key === "batch")
      summary.batchSafes[identity] = (summary.batchSafes[identity] || 0) + 1;
    net[key]++;
    tally[key]++;
    net.rows += rows.length;
    tally.rows += rows.length;
    for (const [i, row] of rows.entries()) {
      for (const field of ["recipient", "amount"]) {
        const old = row[field];
        row[field] =
          field === "amount"
            ? (BigInt(old) > 1n ? BigInt(old) - 1n : 2n).toString()
            : old.slice(0, -1) + (old.endsWith("1") ? "2" : "1");
        const diff = check("payments", JSON.stringify(list), raw);
        assert.ok(diff.ok);
        assert.equal(diff.candidate.severity, "blind");
        assert.equal(diff.changes.length, 1);
        assert.equal(
          diff.changes[0].field,
          "Payment " + (i + 1) + " · " + field,
        );
        assert.equal(
          diff.changes[0].before.toLowerCase(),
          row[field].toLowerCase(),
        );
        assert.equal(diff.changes[0].after.toLowerCase(), old.toLowerCase());
        tally[field + "Tests"]++;
        row[field] = old;
      }
    }
  }
  if (net.direct + net.batch) tally.supportedChains++;
  networks.push(net);
}
for (const group of Object.values(thresholds)) {
  group.largestBatchSource = Math.max(0, ...Object.values(group.batchSafes));
  group.safes = Object.keys(group.safes).length;
  group.batchSafes = Object.keys(group.batchSafes).length;
}
assert.equal(tally.records, tally.pair);
assert.equal(tally.amountTests, tally.rows);
assert.equal(tally.recipientTests, tally.rows);
assert.equal(tally.records, tally.direct + tally.batch + tally.refused);
// Pin denominators so an accidental refusal cannot shrink the test set silently.
// Re-evaluate these alongside docs/18 when changing the corpus or scope.
assert.deepEqual(
  [tally.records, tally.direct, tally.batch, tally.rows, tally.refused],
  [10851, 1558, 215, 2874, 9078],
);
console.log(
  JSON.stringify(
    {
      sha256: createHash("sha256").update(wasm).digest("hex"),
      tally,
      thresholds,
      networks,
      refusals,
    },
    null,
    2,
  ),
);
