import assert from 'node:assert/strict';
import test from 'node:test';
import { waitForWebView } from './webview-startup.mjs';

// Pure data and virtual time. Never load the executable smoke script.
const ok = value => ({ ok: true, json: async () => ({ webSocketDebuggerUrl: value }) });
const ready = ok('synthetic-present');
function clock() {
  let elapsed = 0;
  return {
    now: () => elapsed,
    pause: ms => { assert.ok(ms > 0 && ms <= 200); elapsed += ms; },
    advance: ms => { elapsed += ms; },
  };
}
const running = () => {};

test('ready immediately without a fixed sleep or printing the field', async () => {
  const time = clock();
  const result = await waitForWebView(() => ready, running, time);
  assert.equal(result, 'elapsedMs=0 attempts=1 last=ready ready=1');
  assert.equal(time.now(), 0);
});

test('a cold start can pass beyond the old 30 s limit on the same wait', async () => {
  const time = clock();
  const result = await waitForWebView(() => {
    if (time.now() < 32_000) throw { cause: { code: 'ECONNREFUSED' } };
    return ready;
  }, running, time);
  assert.equal(result, 'elapsedMs=32000 attempts=161 last=ready refused=160 ready=1');
});

test('timeouts report only fixed outcomes and numeric HTTP status', async () => {
  const time = clock();
  const replies = [
    () => { throw { name: 'TimeoutError' }; },
    () => { throw { cause: { code: 'ECONNRESET' } }; },
    () => { throw { message: 'omit-me', cause: { code: 'omit-me' } }; },
    () => ({ ...ready, ok: false, status: 503 }),
    () => ({ ...ready, ok: false, status: 'omit-me' }),
    () => ({ ok: true, json() { throw new SyntaxError('omit-me'); } }),
    () => ({ ok: true, json() { throw { name: 'AbortError' }; } }),
    () => ok('   '), () => ok(true), () => ok({ extra: 'omit-me' }),
  ];
  await assert.rejects(waitForWebView(() => replies.length ? replies.shift()() : ok(null),
    running, time), error => {
    assert.equal(error.message, 'Timed out: installed WebView2 startup (' +
      'elapsedMs=60000 attempts=300 last=missing-field request-timeout=2 reset=1 ' +
      'transport-error=1 http-503=1 http-error=1 invalid-json=1 missing-field=293)');
    return true;
  });
});

test('each request fits the remaining time and late readiness fails', async () => {
  const time = clock();
  const caps = [];
  await assert.rejects(waitForWebView(ms => {
    caps.push(ms);
    time.advance(ms);
    return ms < 2_000 ? ready : ok(null);
  }, running, time), /elapsedMs=60000 attempts=28 last=late-ready/);
  assert.deepEqual(caps, [...Array(27).fill(2_000), 600]);
});

test('a child failure before or during a request is terminal even with a ready reply', async () => {
  for (const before of [true, false]) {
    let calls = 0;
    const failure = new Error('child exited');
    await assert.rejects(waitForWebView(() => { calls++; return ready; }, () => {
      if (before || calls) throw failure;
    }, clock()), error => error === failure);
    assert.equal(calls, before ? 0 : 1);
  }
});
