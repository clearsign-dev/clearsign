// Drive the installed production app through the native WebDriver. No mocks or
// test-only server are compiled into the application.
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { setTimeout as sleep } from 'node:timers/promises';

const application = resolve(process.argv[2] || '');
assert.ok(process.argv[2] && existsSync(application), 'installed application must exist');
const version = JSON.parse(readFileSync(new URL('./package.json', import.meta.url))).version;
const fixture = JSON.parse(readFileSync(new URL(
  '../signing-core/crates/clearsign-cli/tests/fixtures/bybit-safe-tx.json', import.meta.url)));
const windows = process.platform === 'win32';
if (windows) {
  let occupied = false;
  try {
    await fetch('http://127.0.0.1:9222/json/version', { signal: AbortSignal.timeout(2000) });
    occupied = true;
  } catch { /* No previous WebView may supply this test's automation session. */ }
  assert.equal(occupied, false, 'debugging port must be unused before launching the app');
}
// Windows uses Microsoft's documented attach mode. These environment overrides
// affect only this test process; no automation settings are shipped in the app.
const app = windows ? spawn(application, [], {
  stdio: 'inherit', env: {
    ...process.env,
    WEBVIEW2_USER_DATA_FOLDER: mkdtempSync(join(tmpdir(), 'clearsign-webview-')),
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=9222 --remote-debugging-address=127.0.0.1',
  },
}) : null;
let appError;
app?.on('error', error => { appError = error; });
// tauri-driver binds its intermediary to loopback itself on Linux.
const driver = spawn(windows ? 'msedgedriver.exe' : 'tauri-driver', windows ? [
  '--port=4444', '--verbose', `--log-path=${resolve('desktop-webdriver.log')}`,
] : [], {
  stdio: 'inherit', detached: process.platform !== 'win32',
});
let driverError;
driver.on('error', error => { driverError = error; });
let session;
async function command(method, path, body) {
  const response = await fetch(`http://127.0.0.1:4444${path}`, {
    method, headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(60000),
  });
  const result = await response.json();
  assert.ok(response.ok && !result.value?.error, JSON.stringify(result));
  return result.value;
}
async function until(check, label) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (driverError) throw driverError;
    if (appError) throw appError;
    if (app) assert.equal(app.exitCode, null, 'installed app exited before the check completed');
    assert.equal(driver.exitCode, null, 'native driver exited before the check completed');
    if (await check()) return;
    await sleep(200);
  }
  throw new Error(`Timed out: ${label}`);
}
const evaluate = (script, args = []) => command('POST', `/session/${session}/execute/sync`, { script, args });
async function click(id) {
  await evaluate(
    'document.getElementById(arguments[0])?.scrollIntoView({ block: "center", inline: "center" });',
    [id],
  );
  await sleep(100);
  const element = await command('POST', `/session/${session}/element`, { using: 'css selector', value: `#${id}` });
  await command('POST', `/session/${session}/element/${element['element-6066-11e4-a52e-4f735466cecf']}/click`, {});
}
const output = () => evaluate('return document.getElementById("out").innerText');
try {
  await until(async () => {
    try { return (await command('GET', '/status')).ready; } catch { return false; }
  }, 'native driver startup');
  if (windows) {
    await until(async () => {
      try {
        const response = await fetch('http://127.0.0.1:9222/json/version', { signal: AbortSignal.timeout(2000) });
        return response.ok && Boolean((await response.json()).webSocketDebuggerUrl);
      } catch { return false; }
    }, 'installed WebView2 startup');
  }
  console.log('Creating native WebDriver session');
  const opened = await command('POST', '/session', {
    capabilities: { alwaysMatch: windows ? {
      browserName: 'webview2', 'ms:edgeOptions': { debuggerAddress: '127.0.0.1:9222' },
    } : { 'tauri:options': { application } } },
  });
  session = opened.sessionId;
  assert.ok(session, 'native session was created');
  // Linux packages share a runner account. Windows already gets a fresh WebView
  // profile and denies storage access for this document origin.
  await evaluate(`
    try { localStorage.clear(); } catch {}
    try { sessionStorage.clear(); } catch {}
    location.reload();
  `);
  await until(() => evaluate('return document.getElementById("version-line")?.innerText.includes(arguments[0])', [version]), 'Rust build version');
  await click('load-example');
  await until(async () => (await output()).includes('DO NOT SIGN'), 'critical historical review');
  const review = await output();
  assert.match(review, /DELEGATECALL/);
  const displayedHash = await evaluate('return document.querySelector("#out .hash").textContent');
  assert.equal(displayedHash.replace(/\s/g, '').toLowerCase(), fixture.safeTxHash.toLowerCase(), 'exact recomputed Safe hash');
  await evaluate('const el = document.getElementById("json"); el.value += " "; el.dispatchEvent(new Event("input", {bubbles:true}));');
  assert.equal(await output(), '', 'editing removes the old review');
  await click('load-example');
  await until(async () => (await output()).includes('DO NOT SIGN'), 'second review');
  await click('clear');
  assert.equal(await output(), '', 'clear removes the review');
  await evaluate('const el = document.getElementById("json"); el.value = "{"; el.dispatchEvent(new Event("input", {bubbles:true}));');
  await click('review');
  await until(async () => (await output()).length > 0, 'malformed input refusal');
  assert.match(await output(), /cannot|invalid|refus|expected|JSON/i);
  assert.ok(!(await output()).includes(fixture.safeTxHash), 'no stale hash on refusal');
  const oversized = await command('POST', `/session/${session}/execute/async`, {
    script: `const done = arguments[arguments.length - 1];
      window.__TAURI__.core.invoke('review_transaction', {
        jsonText: ' '.repeat(1024 * 1024 + 1), chainId: 1, version: 3,
      }).then(done, error => done({transportError: String(error)}));`, args: [],
  });
  assert.equal(oversized.ok, false, 'Rust IPC boundary refuses oversized input');
  assert.equal(oversized.severity, 'refused');
  assert.match(oversized.message, /limit is 1048576/);
  // Exercise the real command in the installed WebView, not only the browser
  // mock. Here the list is deliberately edited and the ENS proposal is intact.
  const example = file => JSON.parse(readFileSync(new URL(
    '../signing-core/crates/clearsign-api/examples/' + file, import.meta.url)));
  const planned = example('payments.json').payments[0].recipient.toLowerCase();
  const candidate = example('safe-250.json').safeTxHash;
  await click('tab-payments');
  await click('load-example');
  await until(async () => (await output()).includes('1 difference'), 'native payment comparison');
  const diff = await evaluate(`return Array.from(document.querySelectorAll('#out .payment-diff dd'),
    cell => cell.textContent.toLowerCase());`);
  assert.deepEqual(diff, [planned.slice(0, -1) + '7', planned], 'list first, then proposal');
  assert.equal(await evaluate('return document.querySelectorAll("#out .payment-rows li").length'), 4);
  for (const label of ['1 difference', 'No differences']) {
    if (label === 'No differences') {
      await click('toggle-recipient');
      await until(async () => (await output()).includes(label), 'original ENS list');
      assert.equal(await evaluate('return document.querySelectorAll("#out .payment-diff").length'), 0);
    }
    const text = await output();
    assert.match(text, /BLIND/);
    assert.match(text, /1:SELECTOR_IS_NOT_BEHAVIOUR/);
    const hash = await evaluate('return document.querySelector("#out .hash").textContent');
    assert.equal(hash.replace(/\s/g, '').toLowerCase(), candidate.toLowerCase());
  }
  await evaluate(`const plan = document.getElementById("payment-plan");
    plan.value = "{"; plan.dispatchEvent(new Event("input", {bubbles:true}));`);
  assert.equal(await output(), '', 'an edit invalidates the payment comparison');
  await click('review');
  await until(() => evaluate('return Boolean(document.querySelector("#out .refused"))'), 'malformed list');
  assert.equal(await evaluate('return document.querySelectorAll("#out .hash, #out .payment-summary").length'), 0);
  await click('clear');
  assert.equal(await output(), '', 'clear removes the payment refusal');
  assert.equal(await evaluate('return document.getElementById("payment-record").value'), '');
  console.log(`Installed app smoke passed: ${application} (${version})`);
} catch (error) {
  if (windows && existsSync('desktop-webdriver.log')) console.error(readFileSync('desktop-webdriver.log', 'utf8'));
  if (windows) {
    try {
      console.error(execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', `
        Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'clearsign|msedgewebview2' } |
          Select-Object Name,ProcessId,ParentProcessId,ExecutablePath,CommandLine | Format-List;
        Get-Process | Where-Object { $_.ProcessName -match 'clearsign|msedgewebview2' } |
          Select-Object ProcessName,Id,Responding,MainWindowTitle | Format-List;
        Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=(Get-Date).AddMinutes(-5); Level=1,2} -ErrorAction SilentlyContinue |
          Select-Object -First 8 TimeCreated,ProviderName,Id,Message | Format-List
      `], { encoding: 'utf8', timeout: 15000, maxBuffer: 2 * 1024 * 1024 }));
    } catch (diagnosticError) {
      console.error(diagnosticError.stdout?.toString() || diagnosticError.message);
    }
  }
  if (session) {
    try {
      console.error(await evaluate('return document.body.innerText'));
      const screenshot = await command('GET', `/session/${session}/screenshot`);
      writeFileSync('desktop-smoke.png', Buffer.from(screenshot, 'base64'));
    } catch (diagnosticError) { console.error(diagnosticError); }
  }
  throw error;
} finally {
  if (session) {
    try { await command('DELETE', `/session/${session}`); } catch (error) { console.error(error); }
  }
  for (const child of [app, driver].filter(Boolean)) {
    if (!child.pid || child.exitCode !== null) continue;
    try {
      if (windows) execFileSync('taskkill', ['/pid', String(child.pid), '/T', '/F']);
      else process.kill(-child.pid, 'SIGTERM');
    } catch { /* The driver may already have exited with its session. */ }
  }
}
