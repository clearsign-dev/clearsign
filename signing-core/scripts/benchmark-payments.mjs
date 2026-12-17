// Run with node signing-core/scripts/benchmark-payments.mjs. All inputs stay local.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import os from 'node:os';
import { hrtime } from 'node:process';
import { isDeepStrictEqual } from 'node:util';

const read = path => readFileSync(new URL('../' + path, import.meta.url));
const wasm = read('target/wasm32-unknown-unknown/release/clearsign_wasm.wasm');
const planBytes = read('crates/clearsign-api/examples/payments.json');
const safeBytes = read('crates/clearsign-api/examples/safe-250.json');
const plan = JSON.parse(planBytes);
const rows = plan.payments;
const { safeTxHash, ...unclaimed } = JSON.parse(safeBytes);
const json = value => Buffer.from(JSON.stringify(value));
const { instance } = await WebAssembly.instantiate(wasm);
const { memory, cs_alloc, cs_free, cs_payments } = instance.exports;
assert.equal(typeof cs_payments, 'function', 'Rebuild clearsign-wasm with the payment API');
const decoder = new TextDecoder('utf-8', { fatal: true });

// Read memory.buffer afresh after allocations and the call, which can grow memory.
function review(list, record) {
  const a = cs_alloc(list.length);
  assert.ok(a, 'plan allocation failed');
  let b = 0;
  try {
    b = cs_alloc(record.length);
    assert.ok(b, 'record allocation failed');
    new Uint8Array(memory.buffer, a, list.length).set(list);
    new Uint8Array(memory.buffer, b, record.length).set(record);
    const out = cs_payments(a, list.length, b, record.length);
    assert.ok(out, 'null payment reply');
    const size = new DataView(memory.buffer).getUint32(out, true);
    try {
      return JSON.parse(decoder.decode(new Uint8Array(memory.buffer, out + 4, size)));
    } finally {
      cs_free(out, size + 4);
    }
  } finally {
    if (b) cs_free(b, record.length);
    cs_free(a, list.length);
  }
}

// Encode only the fixture's MultiSend(bytes) of packed ERC-20 transfer calls.
// Rebuild lengths and padding even when the number of calls changes.
const word = n => BigInt(n).toString(16).padStart(64, '0');
function call({ token, recipient, amount, op = '00', value = 0, selector = 'a9059cbb', extra = '' }) {
  const data = selector + recipient.slice(2).padStart(64, '0') + word(amount) + extra;
  return op + token.slice(2) + word(value) + word(data.length / 2) + data;
}

function batch(payments) {
  const body = payments.map(call).join('');
  return '0x8d80ff0a' + word(32) + word(body.length / 2) + body.padEnd(Math.ceil(body.length / 64) * 64, '0');
}

assert.equal(rows.length, 4);
assert.equal(batch(rows), unclaimed.data, 'plan does not reproduce fixture calldata');
assert.match(safeTxHash, /^0x[0-9a-f]{64}$/);
const candidate = payments => json({ ...unclaimed, data: batch(payments) });
const fields = ['token', 'recipient', 'amount'];
const normalize = value => value.startsWith('0x') ? value.toLowerCase() : value;

// Compare by position, including the side on which an added or missing row is absent.
function differences(payments) {
  const changes = [];
  for (let i = 0; i < Math.max(rows.length, payments.length); i++) {
    for (const key of fields) {
      const before = rows[i]?.[key] ?? 'absent';
      const after = payments[i]?.[key] ?? 'absent';
      if (before !== after) changes.push({ field: `Payment ${i + 1} · ${key}`, before, after });
    }
  }
  return changes;
}

const counts = {};
const failures = {
  falseNegatives: 0, falsePositives: 0, incorrectChanges: 0, unexpectedRefusals: 0,
  unsupportedAccepted: 0, lostBlind: 0, errors: 0,
};

// A refusal is a pass only for an explicitly unsupported input. Check the entire
// change list so a correct label cannot hide a wrong value or an extra change.
function check(report, expected) {
  assert.equal(report.apiVersion, 1);
  assert.equal(typeof report.ok, 'boolean');
  if (expected === null) {
    if (report.ok) return 'unsupportedAccepted';
    assert.equal(report.severity, 'refused');
    assert.ok(typeof report.message === 'string' && report.message.length > 0);
    assert.ok(!('changes' in report));
    return;
  }
  if (!report.ok) return 'unexpectedRefusals';
  const { candidate: c, changes } = report;
  assert.ok(Array.isArray(changes));
  if (expected.changes.length && !changes.length) return 'falseNegatives';
  if (!expected.changes.length && changes.length) return 'falsePositives';
  const actual = changes.map(({ field, before, after }) => ({
    field, before: normalize(before), after: normalize(after),
  }));
  if (!isDeepStrictEqual(actual, expected.changes)) return 'incorrectChanges';
  assert.equal(report.chainId, plan.chainId);
  assert.equal(c.ok, true);
  const finding = c.findings.find(f => f.code === 'SELECTOR_IS_NOT_BEHAVIOUR' && f.severity === 'BLIND');
  if (c.severity !== 'blind' || !Number.isInteger(finding?.number)) return 'lostBlind';
  if (!c.mustAcknowledge.some(a => a.code === finding.code && a.number === finding.number)) return 'lostBlind';
  assert.equal(c.hashConfirmed, expected.claimed ?? false);
  assert.match(c.hash, /^0x[0-9a-f]{64}$/);
  assert.equal(c.hash === safeTxHash, isDeepStrictEqual(expected.payments, rows));
  assert.deepEqual(report.payments.map(({ token, recipient, amount }) => ({
    token: normalize(token), recipient: normalize(recipient), amount,
  })), expected.payments);
}

function test(group, id, list, record, expected) {
  const count = counts[group] ??= { total: 0, passed: 0 };
  count.total++;
  try {
    const report = review(list, record);
    const failure = check(report, expected);
    if (failure) {
      failures[failure]++;
      console.error(group, id, failure, report.message ?? report.changes);
    } else {
      count.passed++;
    }
  } catch (error) {
    failures.errors++;
    console.error(group, id, error);
  }
}

const original = { payments: rows, changes: [], claimed: true };
const unclaimedBytes = json(unclaimed);
test('fixture', 'claimed', planBytes, safeBytes, original);
test('fixture', 'unclaimed', planBytes, unclaimedBytes, { payments: rows, changes: [] });

function pair(group, id, payments) {
  const record = candidate(payments);
  const changes = differences(payments);
  assert.ok(changes.length, 'empty mutation');
  if (fields.includes(group)) {
    assert.equal(changes.length, 1);
    assert.ok(changes[0].field.endsWith(' · ' + group));
  }
  test(group, id, planBytes, record, { payments, changes });
  test('matched', group + ' ' + id, json({ ...plan, payments }), record, { payments, changes: [] });
}

function* substitutions(hex) {
  for (let i = 0; i < hex.length; i++) {
    for (const digit of '0123456789abcdef') {
      if (digit !== hex[i]) yield hex.slice(0, i) + digit + hex.slice(i + 1);
    }
  }
}

function amounts(amount) {
  const n = BigInt(amount);
  const values = new Set([1n, n - 1n, n + 1n, n / 10n, n * 10n, (1n << 256n) - 1n]);
  for (const bits of [32n, 53n, 64n, 128n, 255n]) {
    const boundary = 1n << bits;
    for (const delta of [-1n, 0n, 1n]) values.add(boundary + delta);
  }
  for (const hex of substitutions(word(n))) values.add(BigInt('0x' + hex));
  return Array.from(values, String);
}

for (const [i, row] of rows.entries()) {
  for (const key of fields) {
    const values = key === 'amount' ? amounts(row.amount)
      : Array.from(substitutions(row[key].slice(2)), hex => '0x' + hex);
    // On these four rows, +1 already occurs among the single-digit replacements.
    assert.equal(new Set(values).size, key === 'amount' ? 64 * 15 + 20 : 40 * 15);
    for (const value of values) {
      const payments = rows.slice();
      payments[i] = { ...row, [key]: value };
      pair(key, `row ${i + 1} = ${value}`, payments);
    }
  }
}

function* permutations(items) {
  if (!items.length) yield [];
  for (const item of items) {
    for (const rest of permutations(items.filter(x => x !== item))) yield [item, ...rest];
  }
}

for (const order of permutations([0, 1, 2, 3])) {
  if (order.some((n, i) => n !== i)) pair('reordered', order.join(','), order.map(i => rows[i]));
}
const extra = { ...rows[0], recipient: '0x' + 'ab'.repeat(20), amount: '1' };
for (let i = 0; i <= rows.length; i++) {
  pair('added', `insert at ${i + 1}`, [...rows.slice(0, i), extra, ...rows.slice(i)]);
}
for (const [i, row] of rows.entries()) {
  pair('added', `append copy of ${i + 1}`, [...rows, row]);
  pair('missing', `remove ${i + 1}`, rows.filter((_, j) => i !== j));
}

const zero = '0x' + '0'.repeat(40);
for (const [i, row] of rows.entries()) {
  for (const patch of [
    { token: zero }, { recipient: zero }, { amount: '0' }, { op: '01' }, { value: 1 },
    { selector: '095ea7b3' }, { extra: '00' },
  ]) {
    const invalid = rows.slice();
    invalid[i] = { ...row, ...patch };
    test('unsupportedCall', `row ${i + 1} ${JSON.stringify(patch)}`, planBytes, candidate(invalid), null);
  }
}
for (const patch of [
  { value: '1' }, { gasPrice: '1' }, { baseGas: 1 }, { safeTxGas: 1 },
  { gasToken: rows[0].token }, { refundReceiver: rows[0].recipient }, { chainId: 10 },
  { operation: 0 }, { to: rows[0].token }, { data: unclaimed.data.slice(0, -2) },
  { data: unclaimed.data + '00' },
]) {
  test('unsupportedSafe', JSON.stringify(patch), planBytes, json({ ...unclaimed, ...patch }), null);
}
for (const amount of [Number(rows[0].amount), '0', '01', '0.1', '0x1', String(1n << 256n)]) {
  const payments = [{ ...rows[0], amount }, ...rows.slice(1)];
  test('invalidPlan', JSON.stringify(amount), json({ ...plan, payments }), unclaimedBytes, null);
}
for (const [id, list] of Object.entries({
  empty: json({ ...plan, payments: [] }),
  tooMany: json({ ...plan, payments: Array(33).fill(rows[0]) }),
  unknownKey: json({ ...plan, memo: 'extra' }),
  duplicateKey: Buffer.from(planBytes.toString().replace('{', '{"chainId":1,')),
  invalidUtf8: Buffer.from([0xff]),
})) test('invalidPlan', id, list, unclaimedBytes, null);

const total = Object.values(counts).reduce((n, c) => n + c.total, 0);
const passed = Object.values(counts).reduce((n, c) => n + c.passed, 0);
const result = {
  platform: `${os.type()} ${os.release()} ${process.arch}, ${os.cpus()[0].model}`,
  node: process.version, v8: process.versions.v8,
  wasmSha256: createHash('sha256').update(wasm).digest('hex'),
  counts, total, passed, failures,
};

// Separate repeat measurements. Validate every reply outside the timed interval.
function measure(record, expected) {
  const samples = [];
  const warmup = 500;
  for (let i = -warmup; i < 2000; i++) {
    const start = hrtime.bigint();
    const reply = review(planBytes, record);
    const us = Number(hrtime.bigint() - start) / 1000;
    assert.equal(check(reply, expected), undefined);
    if (i >= 0) samples.push(us);
  }
  samples.sort((a, b) => a - b);
  const percentile = p => samples[Math.ceil(samples.length * p) - 1];
  return { warmup, samples: samples.length, p50: percentile(0.5), p95: percentile(0.95) };
}

if (passed === total) {
  const payments = rows.slice();
  payments[0] = { ...rows[0], recipient: rows[0].recipient.slice(0, -1) + '7' };
  assert.notEqual(payments[0].recipient, rows[0].recipient);
  result.microseconds = {
    fixture: measure(safeBytes, original),
    changedRecipient: measure(candidate(payments), { payments, changes: differences(payments) }),
  };
} else {
  process.exitCode = 1;
}
console.log(JSON.stringify(result, null, 2));
