import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  checkText, isReviewResponse, MAX_PLAN_BYTES, MAX_RECORD_BYTES, readPaymentReport,
} from '../src/core/reviewPayload.ts';

const read = path => readFileSync(new URL(path, import.meta.url));
const expectedHash = '0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb';
const changedHash = '0x9e7bee87533b96f73e98d156bc8c4a0c9a9c7164358069de7d2ea664b400e694';
const first = '0x75d91395CD36f24f990bbdE69993cB20B96EcFa6';
const alternate = '0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7';
const source = fileURLToPath(new URL('test-bridge.py', import.meta.url));
const replies = JSON.parse(execFileSync('python3', ['-I', '-S', '-B', source], { encoding:'utf8' }));
const parse = value => readPaymentReport(JSON.stringify(value));

test('mobile examples are identical to the Rust inputs', () => {
  for (const name of ['payments.json', 'safe-250.json']) {
    assert.deepEqual(read('../assets/fixtures/' + name),
      read('../../signing-core/crates/clearsign-api/examples/' + name));
  }
});

test('the ENS demo changes only the proposed recipient, then restores the confirmed public batch', () => {
  const changed = parse(replies.proposal);
  const original = parse(replies.list);
  assert.deepEqual(changed.changes, [{ field: 'Payment 1 · recipient', before: first, after: alternate }]);
  assert.equal(original.payments[0].recipient, first);
  assert.deepEqual(changed.payments, [
    { ...original.payments[0], recipient: alternate }, ...original.payments.slice(1),
  ]);
  assert.equal(changed.candidate.hash, changedHash);
  assert.equal(changed.candidate.hashConfirmed, false);
  assert.deepEqual(original.changes, []);
  assert.equal(original.candidate.hash, expectedHash);
  assert.equal(original.candidate.hashConfirmed, true);
  for (const { candidate, chainId } of [changed, original]) {
    assert.equal(chainId, '1');
    assert.equal(candidate.severity, 'blind');
    assert.ok(candidate.findings.some(f => f.number === 1 && f.severity === 'BLIND' &&
      f.code === 'SELECTOR_IS_NOT_BEHAVIOUR'));
    assert.ok(candidate.findings.some(f => f.severity === 'WARNING' && f.code === 'SAFE_MULTISEND_BATCH'));
    assert.deepEqual(candidate.mustAcknowledge, [{ number: 1, code: 'SELECTOR_IS_NOT_BEHAVIOUR' }]);
  }
});

test('a changed proposal that still claims the public hash is refused without a comparison', () => {
  assert.equal(replies.staleHash.ok, false);
  assert.equal(replies.staleHash.severity, 'refused');
  assert.throws(() => parse(replies.staleHash), /hash.*does not match/i);
  for (const key of ['candidate', 'changes', 'payments', 'hash', 'hashConfirmed']) {
    assert.ok(!Object.hasOwn(replies.staleHash, key));
  }
});

test('one change in the list only, same proposed hash and blind finding', () => {
  const report = parse(replies.list);
  const changed = parse(replies.changed);
  assert.deepEqual(report.changes, []);
  assert.equal(report.payments.length, 4);
  assert.equal(report.chainId,'1');
  assert.equal(report.candidate.hash,expectedHash);
  assert.equal(report.candidate.severity,'blind');
  assert.deepEqual(report.candidate,changed.candidate);
  assert.equal(changed.candidate.hashConfirmed, true);
  assert.deepEqual(changed.payments, report.payments);
  assert.deepEqual(changed.changes, [{ field: 'Payment 1 · recipient', before: alternate, after: first }]);
  assert.deepEqual(changed.candidate.mustAcknowledge,[{number:1,code:'SELECTOR_IS_NOT_BEHAVIOUR'}]);
  assert.equal(parse({...report,chainId:'18446744073709551615'}).chainId,'18446744073709551615');
});

test('an unknown domain option cannot select automatic review through the native ABI', () => {
  assert.deepEqual(replies.unknownVersion, {
    apiVersion: 1,
    ok: false,
    severity: 'refused',
    message: 'Safe domain version must be 0, 1 or 3',
  });
});

test('refusals and incomplete comparisons never become a match', () => {
  const valid = replies.list;
  assert.equal(replies.duplicate.ok,false);
  assert.throws(()=>parse(replies.duplicate), /duplicate/i);
  for (const patch of [{apiVersion:2},{chainId:1},{chainId:'18446744073709551616'},
    {candidate:replies.refused},{candidate:null},{changes:undefined},{payments:[]},
    {changes:[{}]},{payments:[{...valid.payments[0],amount:1}]},
    {payments:Array(33).fill(valid.payments[0])}]) {
    assert.throws(()=>parse({...valid,...patch}));
  }
});

test('real single record, wrong-domain refusal and missing review fields', () => {
  const {incident,refused} = replies;
  assert.ok(isReviewResponse(incident));
  assert.equal(incident.severity,'critical');
  assert.equal(incident.domain,'v1.1.x'); // Stable API v1 key for the shared legacy format.
  assert.equal(incident.chainBound,false);
  assert.ok(incident.sections.some(section => section.fields.some(([field, value]) =>
    field === 'Contract version domain' && value === 'v1.1.x or v1.2.0')));
  assert.ok(incident.findings.some(finding =>
    finding.code === 'SIGNATURE_NOT_CHAIN_BOUND' &&
    finding.message.includes('could be reused on another network')));
  assert.ok(isReviewResponse(refused));
  assert.equal(refused.ok,false);
  assert.equal(isReviewResponse({...refused,hash:expectedHash}),false);
  for (const patch of [{hash:'0x12'},{severity:'clear'},{chainBound:true},{findings:null},
    {sections:null},{sections:[{title:'Test',fields:[[null,'yes']]}]},{hashConfirmed:undefined},
    {mustAcknowledge:[]},{mustAcknowledge:[{number:1,code:'different'}]}]) {
    assert.equal(isReviewResponse({...incident,...patch}),false);
  }
});

test('UTF-8 lengths are measured in bytes and isolated surrogates are rejected', () => {
  for (const limit of [MAX_PLAN_BYTES,MAX_RECORD_BYTES]) {
    checkText('🚦'.repeat(limit/4),limit);
    assert.throws(()=>checkText('🚦'.repeat(limit/4) + 'x',limit));
    assert.throws(()=>checkText('x'.repeat(limit+1),limit));
    assert.throws(()=>checkText('x\ud800',limit));
  }
});
