import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const checker = fileURLToPath(new URL('./check-npm-audit.mjs', import.meta.url));
const clean = { vulnerabilities: {}, metadata: { vulnerabilities: { total: 0 } } };

function check(t, report) {
  const directory = mkdtempSync(join(tmpdir(), 'clearsign-audit-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const path = join(directory, 'audit.json');
  writeFileSync(path, JSON.stringify(report));
  return spawnSync(process.execPath, [checker, path], { encoding: 'utf8' });
}

test('accepts a clean audit', (t) => {
  const result = check(t, clean);
  assert.equal(result.status, 0, result.stderr);
});

test('rejects a previously allowed advisory even with a zero summary', (t) => {
  const zod = { via: [{ url: 'https://github.com/advisories/GHSA-mrhx-c7xc-m3w5' }] };
  const result = check(t, { ...clean, vulnerabilities: { zod } });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /GHSA-mrhx-c7xc-m3w5/);
});

test('rejects incomplete, failed, or inconsistent reports', (t) => {
  for (const report of [
    { vulnerabilities: {} },
    { metadata: clean.metadata },
    { ...clean, vulnerabilities: [] },
    { ...clean, error: { message: 'registry unavailable' } },
    { ...clean, metadata: { vulnerabilities: { total: 1 } } },
  ]) {
    assert.equal(check(t, report).status, 1);
  }
});
