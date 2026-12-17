// Run inside the same disposable, offline Chrome profile as smoke-test.mjs.
import { readFileSync } from 'node:fs';

const examples = new URL('../signing-core/crates/clearsign-api/examples/', import.meta.url);
const plan = readFileSync(new URL('payments.json', examples), 'utf8');
const record = readFileSync(new URL('safe-250.json', examples), 'utf8');

// This function is evaluated in Chrome. Only user-facing controls and the
// desktop test double below are accessible, not the page's module bindings.
async function exercise(plan, record, desktop) {
  const checks = [];
  const check = (name, pass) => checks.push([name, Boolean(pass)]);
  const $ = id => document.getElementById(id);
  const find = selector => $('out').querySelector(selector);
  const text = () => $('out').innerText;
  const hash = () => find('.hash')?.textContent.replace(/\s/g, '');
  const tick = () => new Promise(resolve => setTimeout(resolve, 10));
  const waitFor = async predicate => {
    for (let i = 0; i < 200 && !predicate(); i++) await tick();
    if (!predicate()) throw new Error('Timed out waiting for ' + predicate);
  };
  const edit = (id, value) => {
    $(id).value = value;
    $(id).dispatchEvent(new Event('input', { bubbles: true }));
  };
  const file = (id, value, drop = false) => {
    const data = new DataTransfer();
    data.items.add(value);
    if (drop) {
      $(id).dispatchEvent(new DragEvent('drop', { dataTransfer: data, cancelable: true }));
    } else {
      const picker = $(id + '-file');
      picker.files = data.files;
      picker.dispatchEvent(new Event('change'));
    }
  };
  const compare = async () => { $('review').click(); await tick(); };
  const cleared = () => !text() && !hash() && $('record').hidden && !$('domain-note').textContent;
  const refused = () => find('.refused') && !find('.payment-summary') && !hash() && $('record').hidden;
  const list = 'payment-plan';
  const proposal = 'payment-record';
  const expectedHash = JSON.parse(record).safeTxHash;
  const historyBefore = localStorage.getItem('clearsign.history.v1');
  check('payment comparison is opt-in', $('pane-payments').hidden && $('tab-payments').getAttribute('aria-selected') === 'false');
  $('tab-payments').click();
  check('switching modes drops the old result and starts empty', cleared() && !$(list).value && !$(proposal).value);

  if (desktop) {
    const exact = ' \r\n' + plan.replaceAll('\n', '\r\n') + ' ';
    file(list, new File([exact], 'plan.json'));
    file(proposal, new File([record], 'record.json'), true);
    await waitFor(() => !$('review').disabled);
    await compare();
    const first = window.calls[0];
    check('desktop receives both original files including CRLF', first?.plan === exact && first.record === record);
    edit(list, plan);
    first.resolve(window.reply);
    await tick();
    check('late native reply cannot restore an edited result', cleared());
    await compare();
    window.calls[1].resolve(window.reply);
    await tick();
    check('desktop renders complete values, CRITICAL and acknowledgements as text',
      text().includes('CRITICAL') && text().includes('1:TEST_CRITICAL') && hash() === expectedHash
      && text().includes('<b>text</b>') && !find('b') && text().includes('18446744073709551615'));
    await compare();
    $('tab-paste').click();
    window.calls[2].resolve(window.reply);
    await tick();
    check('leaving payment mode discards a pending comparison and both files',
      cleared() && !$(list).value && !$(proposal).value);
    return checks;
  }

  await compare();
  check('missing inputs refuse without exposing a result', refused());
  $('load-example').click();
  await waitFor(() => !!find('.payment-summary'));
  const normal = value => value.replaceAll('\r\n', '\n');
  const values = [...$('out').querySelectorAll('.payment-diff dd')].map(n => n.textContent.toLowerCase());
  const recipient = JSON.parse(plan).payments[0].recipient;
  const changed = recipient.slice(0, -1) + '7';
  check('ENS demo changes one list digit and preserves the public record',
    $(list).value === normal(plan.replace(recipient, changed)) && $(proposal).value === normal(record));
  check('the one complete recipient difference is oriented list to proposal',
    values.length === 2 && values[0] === changed && values[1] === recipient
    && text().includes('Payment 1 · recipient') && text().includes('1 difference'));
  check('the candidate hash, four rows, BLIND and acknowledgement survive the difference',
    hash() === expectedHash && text().includes('BLIND') && text().includes('1:SELECTOR_IS_NOT_BEHAVIOUR')
    && $('out').querySelectorAll('.payment-rows li').length === 4);
  edit('compare-hash', expectedHash);
  check('wallet hash comparison still works', !!find('.cmp-ok'));
  let copied;
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async value => { copied = value; } } });
  $('record').click();
  await tick();
  delete navigator.clipboard;
  check('copied report includes the demo, difference, hash and warning',
    copied?.includes('ENS demo') && copied.includes(expectedHash) && copied.toLowerCase().includes(changed)
    && copied.toLowerCase().includes(recipient) && copied.includes('1:SELECTOR_IS_NOT_BEHAVIOUR'));
  $('toggle-recipient').click();
  await tick();
  check('a matching list keeps the BLIND result without old differences',
    text().includes('No differences') && !find('.payment-diff') && text().includes('BLIND')
    && hash() === expectedHash && !find('.cmp-ok'));

  const shorter = JSON.parse(plan);
  shorter.payments.pop();
  edit(list, JSON.stringify(shorter));
  await compare();
  check('missing rows show absent on the list side of all three fields',
    $('out').querySelectorAll('.payment-diff li').length === 3
    && [...$('out').querySelectorAll('.payment-diff dd:first-of-type')].every(cell => cell.textContent === 'absent')
    && text().includes('Payment 4 · amount'));
  edit(list, plan.replace('{', '{"chainId":1,'));
  check('editing the list invalidates the comparison', cleared());
  await compare();
  check('duplicate keys reach the Rust reader', refused() && /duplicate/i.test(text()));
  edit(list, plan.replace('{', '{"<b>text</b>":1,'));
  await compare();
  check('refusal text stays inert', refused() && text().includes('<b>text</b>') && !find('b'));
  edit(list, plan.replace('5500000000', '5500000001').replace(recipient, changed));
  await compare();
  check('all changed fields and raw values are visible', $('out').querySelectorAll('.payment-diff li').length === 2
    && text().includes('5500000001') && text().includes('5500000000'));
  edit(proposal, record.replace(expectedHash, '0x' + '0'.repeat(64)));
  check('editing the proposal invalidates the comparison', cleared());
  await compare();
  check('inconsistent hash refuses without a stale comparison', refused());
  edit(list, plan.replace('"chainId": 1', '"chainId": 10'));
  edit(proposal, record.replace('{', '{"chainId":1,'));
  await compare();
  check('a chain conflict refuses', refused() && /chain/i.test(text()));

  const direct = JSON.parse(record);
  const one = JSON.parse(plan);
  one.executor = 'direct';
  one.payments.length = 1;
  delete direct.safeTxHash;
  direct.operation = 0;
  direct.to = one.payments[0].token;
  direct.data = '0x' + direct.data.match(/a9059cbb[0-9a-f]{128}/)[0];
  const large = '18446744073709551615';
  edit(list, JSON.stringify(one).replace('"chainId":1', '"chainId":' + large));
  edit(proposal, JSON.stringify(direct));
  await compare();
  const directHash = hash();
  check('full u64 chain ID and absent claim are explicit',
    find('.payment-summary')?.textContent.includes(large) && !!directHash && text().includes('Computed only'));

  for (const [id, max] of [[list, 32768], [proposal, 1048576]]) {
    let read = false;
    const largeFile = new File([' '.repeat(max + 1)], 'large.json');
    largeFile.arrayBuffer = () => { read = true; };
    file(id, largeFile, true);
    check(id + ' rejects oversized files before reading', !read && refused() && !$(id).value);
  }
  file(list, new File([new Uint8Array([255])], 'invalid.json'));
  await waitFor(() => !$('review').disabled);
  check('invalid UTF-8 cannot become replacement characters', refused() && !$(list).value);
  file(list, new File([plan], 'list.json'));
  file(proposal, new File([record], 'proposal.json'), true);
  await waitFor(() => !$('review').disabled);
  await compare();
  check('concurrent picker and drop reads compare the two files', hash() === expectedHash && text().includes('No differences'));
  edit(list, plan + 'é'.repeat(16384));
  await compare();
  check('paste limits count bytes before comparison', refused() && text().includes('32 KiB'));
  let finish;
  const delayed = new File(['{}'], 'delayed.json');
  delayed.arrayBuffer = () => new Promise(resolve => { finish = resolve; });
  file(proposal, delayed, true);
  $('clear').click();
  finish(new TextEncoder().encode(record).buffer);
  await tick();
  check('clear cancels delayed imports', !$(list).value && !$(proposal).value && cleared());
  check('no payment input or report entered history', localStorage.getItem('clearsign.history.v1') === historyBefore);
  $('tab-paste').click();
  edit('json', JSON.stringify(direct));
  edit('chain', large);
  edit('version', '3');
  await compare();
  check('single review preserves the same full-width chain and hash', !!directHash && hash() === directHash);
  $('load-example').click();
  await tick();
  check('single-record Bybit review remains available', /do not sign/i.test(text())
    && text().includes('SAFE_DELEGATECALL') && !find('.payment-summary'));
  return checks;
}

async function checkLayout({ check, evaluate, send }) {
  await evaluate("document.getElementById('tab-payments').click(); document.getElementById('load-example').click()");
  for (const width of [1180, 375]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 900, mobile: false, deviceScaleFactor: 1 });
    const fits = await evaluate(`(() => {
      const badge = document.querySelector('#out .verdict .mark');
      const fields = document.querySelectorAll('.payment-diff dd, .hash, .findings, .ackbox');
      return badge?.textContent === 'BLIND' && badge.offsetWidth > 0 && fields.length >= 5
        && [...fields].every(node => node.scrollWidth <= node.clientWidth + 1)
        && [...document.querySelectorAll('.hash .g')].every(node => node.getClientRects().length === 1);
    })()`);
    check('payment warning and full values fit at ' + width + 'px', fits);
  }
  await send('Emulation.clearDeviceMetricsOverride');
}

// The native command has Rust tests. Drive the generated desktop page with
// delayed IPC responses to exercise races that synchronous Wasm cannot model.
function desktopBridge(hash) {
  window.calls = [];
  window.reply = {
    ok: true, chainId: '18446744073709551615', payments: [],
    changes: [{ field: 'Test', before: '<b>text</b>', after: 'absent' }],
    candidate: {
      ok: true, severity: 'critical', hash, hashConfirmed: true, chainBound: true, domain: 'v1.3.0',
      sections: [], findings: [{ severity: 'CRITICAL', code: 'TEST_CRITICAL', message: 'Test finding' }],
      mustAcknowledge: [{ number: 1, code: 'TEST_CRITICAL' }],
    },
  };
  window.__TAURI__ = { core: { invoke: async (name, args) => {
    if (name === 'build_info') return { name: 'bridge', version: 'test' };
    if (name === 'review_transaction') return { ok: false, message: 'single' };
    if (name !== 'check_payments') throw new Error('Unexpected command ' + name);
    return new Promise(resolve => window.calls.push({ ...args, resolve }));
  } } };
}

export async function paymentSmoke({ check, evaluate, send }) {
  for (const desktop of [false, true]) {
    console.log(desktop ? 'desktop payment UI with delayed test bridge:' : 'standalone payment review:');
    if (desktop) {
      await send('Page.addScriptToEvaluateOnNewDocument', {
        source: '(' + desktopBridge + ')(' + JSON.stringify(JSON.parse(record).safeTxHash) + ')',
      });
      await send('Page.navigate', { url: new URL('../desktop/src/index.html', import.meta.url).href });
      for (let i = 0; i < 100; i++) {
        if (await evaluate("document.getElementById('version-line')?.textContent.includes('bridge test')")) break;
        await new Promise(resolve => setTimeout(resolve, 30));
      }
    }
    const results = await evaluate('(' + exercise + ')(...' + JSON.stringify([plan, record, desktop]) + ')');
    check('payment checks completed', results?.length > 0);
    for (const [label, pass] of results || []) check(label, pass);
    if (!desktop) await checkLayout({ check, evaluate, send });
  }
}
