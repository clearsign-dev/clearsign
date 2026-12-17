import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

test('the shared page declares UTF-8 before its non-ASCII content', () => {
  const template = readFileSync(new URL('./index.template.html', import.meta.url), 'utf8');
  assert.ok(template.startsWith('<meta charset="utf-8">'));
});

test('desktop configuration exposes the bridge used by its backend', async () => {
  const config = JSON.parse(readFileSync(new URL('../desktop/src-tauri/tauri.conf.json', import.meta.url)));
  assert.equal(config.app.withGlobalTauri, true);
  const calls = [];
  const context = vm.createContext({
    window: { __TAURI__: { core: { invoke: async (name, args) => {
      calls.push({ name, args });
      return { ok: true };
    } } } },
  });
  vm.runInContext(readFileSync(new URL('./backend-desktop.js', import.meta.url), 'utf8'), context);
  assert.equal((await context.review('{}', 1, 3)).ok, true);
  assert.equal(JSON.stringify(calls), JSON.stringify([
    { name: 'review_transaction', args: { jsonText: '{}', chainId: 1, version: 3 } },
  ]));
});

test('payment IPC keeps the original texts separate and the returned chain ID exact', async () => {
  const plan = ' \r\n{"chainId":18446744073709551615,"amount":"1","amount":"2"}\r\n';
  const record = '{"safe":"0x…"}\n';
  const reply = { ok: true, chainId: '18446744073709551615', changes: [], candidate: { severity: 'blind' } };
  const calls = [];
  const invoke = async (name, args) => {
    calls.push([name, args]);
    return reply;
  };
  const context = vm.createContext({ window: { __TAURI__: { core: { invoke } } } });
  vm.runInContext(readFileSync(new URL('./backend-desktop.js', import.meta.url), 'utf8'), context);
  assert.equal(await context.checkPayments(plan, record), reply);
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [['check_payments', { plan, record }]]);
});

test('failed payment IPC is a refusal without a candidate or a change list', async () => {
  const invoke = async () => { throw new Error('bridge unavailable'); };
  const context = vm.createContext({ window: { __TAURI__: { core: { invoke } } } });
  vm.runInContext(readFileSync(new URL('./backend-desktop.js', import.meta.url), 'utf8'), context);
  const result = await context.checkPayments('{}', '{}');
  assert.equal(result.ok, false);
  assert.equal(result.severity, 'refused');
  assert.match(result.message, /bridge unavailable/);
  assert.equal(result.candidate, undefined);
  assert.equal(result.changes, undefined);
});
