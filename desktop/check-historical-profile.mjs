// Disposable rehearsal on a fresh GitHub runner with the two public examples only.
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { waitForWebView } from './webview-startup.mjs';

assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.env.RUNNER_ENVIRONMENT,'github-hosted');
assert.equal(process.env.GITHUB_REF,'refs/heads/codex/verify-desktop-migration');
const phase = process.argv[3];
assert(['seed','adopt','restart','rollback','observe'].includes(phase));
const old=phase==='seed'||phase==='rollback'||phase==='observe';
const application = resolve(process.argv[2] || '');
assert.ok(process.argv[2] && existsSync(application), 'installed application must exist');
const version=old?'0.1.7':'0.1.8';
import {writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const receipt = join(process.env.RUNNER_TEMP,'profile-proof.json');
const digest = text => createHash('sha256').update(text).digest('hex');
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
    WEBVIEW2_USER_DATA_FOLDER: join(process.env.RUNNER_TEMP,'proof-webview'),
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=9222 --remote-debugging-address=127.0.0.1',
  },
}) : null;
let appError;
app?.on('error', error => { appError = error; });
// tauri-driver binds its intermediary to loopback itself on Linux.
const driver = spawn(windows ? 'msedgedriver.exe' : 'tauri-driver', windows ? [
  '--port=4444',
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
function checkRunning() {
  if (driverError) throw driverError;
  if (appError) throw appError;
  if (app) {
    assert.equal(app.signalCode, null, 'installed app was terminated before the check completed');
    assert.equal(app.exitCode, null, 'installed app exited before the check completed');
  }
  assert.equal(driver.signalCode, null, 'native driver was terminated before the check completed');
  assert.equal(driver.exitCode, null, 'native driver exited before the check completed');
}
async function until(check, label) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    checkRunning();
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
    const summary = await waitForWebView(
      timeout => fetch('http://127.0.0.1:9222/json/version', { signal: AbortSignal.timeout(timeout) }),
      checkRunning,
    );
    console.log('Installed WebView2 ready ' + summary);
  }
  console.log('Creating native WebDriver session');
  const opened = await command('POST', '/session', {
    capabilities: { alwaysMatch: windows ? {
      browserName: 'webview2', 'ms:edgeOptions': { debuggerAddress: '127.0.0.1:9222' },
    } : { 'tauri:options': { application } } },
  });
  session = opened.sessionId;
  assert.ok(session, 'native session was created');
  await until(() => evaluate('return document.getElementById("version-line")?.innerText.includes(arguments[0])',[version]),'release version');
  await until(async () => (await output()).includes('DO NOT SIGN'),'built-in public example');
  assert.equal(await evaluate('return document.title'),old?'ClearSign':'Taldoko');
  const rawHash = await evaluate('return document.querySelector("#out .hash").textContent');
  assert.equal(rawHash.replace(/\s/g,'').toLowerCase(), fixture.safeTxHash.toLowerCase());
  const read = () => evaluate(`const el = id=>document.getElementById(id);
    let result = {
      theme:document.documentElement.getAttribute("data-theme"),
      count:el("history").childElementCount,
      notice:Boolean(el("old-history")&&!el("old-history").hidden),
      hidden:el("history-panel").hidden
    };
    try {
      return {...result, stored:localStorage.getItem("clearsign.history.v1"), pref:localStorage.getItem("clearsign.theme"), available:true};
    } catch(e) {
      return {...result, available:false, reason:e.name};
    }`);
  const initial=await read();
  console.log('Start', phase, JSON.stringify({theme:initial.theme,pref:initial.pref,count:initial.count,notice:initial.notice,hidden:initial.hidden,storage:initial.available}));
  if (phase==='seed') {
    assert(!existsSync(receipt));
    await click("theme");
    await click("load-example");
    await until(async()=> (await read()).count>=2,'a second local entry');
    const v=await read();
    assert(['light','dark'].includes(v.theme));
    if(v.available){
      assert.equal(v.pref,v.theme);
      assert.equal(JSON.parse(v.stored).length,2);
      console.log('Previous release saved theme and two public reviews');
    } else {
      assert.equal(v.reason,'SecurityError');
      console.log('Storage unavailable in old app. Cross-session continuity cannot be checked.');
    }
    writeFileSync(receipt,JSON.stringify({available:v.available,theme:v.theme,history:v.available?digest(v.stored):null}),{flag:'wx'});
  } else {
    const before=JSON.parse(readFileSync(receipt));
    assert.equal(initial.available,before.available,'storage availability');
    if(phase==="observe") {
      assert(initial.available);
      assert.equal(initial.count,JSON.parse(initial.stored).length);
      console.log("Same-version observation",process.env.SHUTDOWN,"count",initial.count,"theme retained",initial.pref===before.theme,"saved pair intact",digest(JSON.stringify(JSON.parse(initial.stored).slice(1)))===before.history);
    } else {
    if(initial.available){
      assert.equal(initial.theme,before.theme,'theme continuity');
      assert.equal(initial.pref,before.theme,'saved theme');
    }
    if(phase==='adopt'){
      if (initial.available) {
        assert.equal(initial.count,2);
        assert.equal(initial.notice,true);
        assert.equal(initial.hidden,false);
        assert.equal(digest(initial.stored),before.history);
        console.log('Both legacy reviews present and unchanged. Theme restored.');
      } else {
        assert.equal(initial.count,0);
        assert(!initial.notice);
      }
      await click("load-example");
      await until(async()=>(await read()).count===initial.count+1,'current review');
      const v=await read();
      if (initial.available) assert.equal(digest(v.stored),before.history,'new review was persisted');
      await click("forget");
      const final=await read();
      assert.equal(final.hidden,true);
      assert.equal(final.count,0);
      assert.equal(final.notice,false);
      if (initial.available) {
        assert.equal(final.stored,null);
        assert.equal(final.pref,before.theme);
      }
      assert((await output()).includes('DO NOT SIGN'));
      await click("load-example");
      await until(async()=>(await read()).count===1,'after forget');
      if (initial.available) assert.equal((await read()).stored,null);
      console.log('Forget removed history and kept the displayed review. Made one new review.');
    } else if(phase==='restart') {
      assert.equal(initial.count,0);
      assert(!initial.notice && initial.hidden);
      if(initial.available) assert.equal(initial.stored,null);
      console.log('Restart did not restore forgotten reviews or save the new review');
    } else {
      assert.equal(initial.count,1);
      if(initial.available) assert.equal(JSON.parse(initial.stored).length,1);
      console.log('Old app started with just its own public example on rollback');
    }
    }
  }
  console.log('Phase passed', phase, version, 'storage',initial.available);
  assert(['close','immediate','delayed'].includes(process.env.SHUTDOWN));
  await sleep(process.env.SHUTDOWN==='delayed' && phase==='seed'?6500:1500);
  if (windows && (phase!=='seed'||process.env.SHUTDOWN==='close')) {
    // Ask the application's own window to close and allow the WebView to flush.
    assert(Number.isInteger(app.pid) && app.pid>0);
    execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',
      '$p = Get-Process -Id '+app.pid+' -ErrorAction Stop; if ($p.ProcessName -ne "clearsign-desktop" -or !$p.CloseMainWindow()) { exit 2 }; if (!$p.WaitForExit(20000)) { exit 3 }']);
    await sleep(1500);
    console.log('Application window closed normally');
    session = null;
  }
} finally {
  // Limit output to the failed assertion or bounded startup diagnostics.
  // Do not dump browser contents, unrelated process arguments or event logs.
  if (session) {
    try { await command('DELETE', `/session/${session}`); } catch (error) { console.error(error); }
  }
  for (const child of [app, driver].filter(Boolean)) {
    if (!child.pid || child.exitCode !== null || child.signalCode !== null) continue;
    try {
      if (windows) execFileSync('taskkill', ['/pid', String(child.pid), '/T', '/F']);
      else process.kill(-child.pid, 'SIGTERM');
    } catch { /* The driver may already have exited with its session. */ }
  }
}
