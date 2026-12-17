import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { compileFunction } from 'node:vm';
import ts from 'typescript';
// This entry point is also run by the mobile workflow.
import './draft-cases.mjs';

// Exercise the actual helper with in-memory Expo modules. No native picker,
// temporary files, real filesystem deletion, or generated JS on disk.
const source = readFileSync(new URL('../src/core/importFile.ts', import.meta.url), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
});
const load = compileFunction(outputText, ['exports', 'require', 'TextDecoder'], { filename: 'importFile.ts' });
const android = 'file:///data/user/0/dev.clearsign.mobile/cache/';
const ios = 'file:///var/mobile/Containers/Data/Application/ABCD/Library/Caches/';
const uuid = '4f2a66cc-1a82-4e3f-812b-ae2f281826cc';
const copy = android + 'DocumentPicker/' + uuid + '.json';
const other = android + 'DocumentPicker/1959bc55-28ad-4a7f-a957-999485c66419.txt';
const original = 'file:///storage/emulated/0/Download/private.json';
const nativeError = () => { throw new Error('private.json at ' + original); };

function fixture(options = {}) {
  const bytes = Buffer.from(options.bytes ?? '{}');
  const calls = { paths: [], modes: [], requests: [], deleted: [], events: [] };
  const assets = options.assets ?? [{ uri: copy, name: 'private.json', size: bytes.length }];
  const picker = {
    async getDocumentAsync(params) {
      calls.picker = params;
      if (options.pick) return options.pick();
      return { canceled: false, assets };
    },
  };
  const Paths = {
    cache: { uri: options.cache ?? android },
    info: () => ({ exists: true, isDirectory: options.directory ?? false }),
  };
  class File {
    constructor(uri) {
      calls.paths.push(uri);
      this.uri = options.resolved ?? uri;
      this.exists = true;
    }
    get size() { return options.stat ? options.stat() : bytes.length; }
    open(mode) {
      calls.modes.push(mode);
      if (options.fail === 'open') nativeError();
      let offset = 0;
      return {
        get size() { return options.handleSize ? options.handleSize() : bytes.length; },
        get offset() { return options.offset ?? offset; },
        async readBytes(length) {
          calls.requests.push(length);
          if (options.fail === 'read') nativeError();
          await options.onRead?.();
          const part = bytes.subarray(offset, offset + Math.min(length, options.chunk ?? length));
          offset += part.length;
          return new Uint8Array(part);
        },
        close() {
          calls.events.push('close');
          if (options.fail === 'close') nativeError();
        },
      };
    }
    delete() {
      calls.events.push('delete');
      calls.deleted.push(this.uri);
      if (options.fail === 'delete') nativeError();
    }
  }
  const modules = { 'expo-document-picker': picker, 'expo-file-system': { Paths, File, FileMode: { ReadOnly: 'r' } } };
  const exports = {};
  load(exports, name => modules[name], 'decoder' in options ? options.decoder : TextDecoder);
  return { pick: exports.pickJsonFile, calls };
}

test('uses one cached document and returns null only for cancellation', async () => {
  const { pick, calls } = fixture({ pick: () => ({ canceled: true, assets: null }) });
  assert.equal(await pick(12), null);
  assert.deepEqual(calls.picker, {
    type: ['application/json', 'text/json', 'text/plain'], multiple: false, copyToCacheDirectory: true,
  });
  assert.deepEqual(calls.paths, []);
  for (const response of [null, {}, { assets: [] }, { canceled: false, assets: null }]) {
    await assert.rejects(fixture({ pick: () => response }).pick(12));
  }
  await assert.rejects(fixture({ pick: nativeError }).pick(12), error => !error.message.includes('private'));
});

test('rejects invalid limits before picking', async () => {
  for (const limit of [0, -5, 0.5, NaN, Infinity, 1024 * 1024 + 1]) {
    const { pick, calls } = fixture();
    await assert.rejects(pick(limit), RangeError);
    assert.equal(calls.picker, undefined);
  }
});

test('cleans returned copies on cancellation and handles unreadable asset metadata', async () => {
  const cancelled = fixture({ pick: () => ({ canceled: true, assets: [{ uri: copy }, { uri: original }] }) });
  assert.equal(await cancelled.pick(5), null);
  assert.deepEqual(cancelled.calls.deleted, [copy]);
  assert.deepEqual(cancelled.calls.modes, []);
  const failed = fixture({ assets: [{ uri: copy, get size() { nativeError(); } }] });
  await assert.rejects(failed.pick(5), error => !error.message.includes('private'));
  assert.deepEqual(failed.calls.deleted, [copy]);
});

test('returns exact UTF-8 across partial reads and closes before deleting on both platforms', async () => {
  const text = '\uFEFF {"chainId":18446744073709551615,"x":"é☃🌕%20�","x":2}\r\n';
  for (const [cache, uri] of [
    [android, copy], [android, copy.slice(0, -4)], [ios, ios + 'DocumentPicker/' + uuid.toUpperCase() + '.JSON'],
  ]) {
    const { pick, calls } = fixture({ cache, bytes: text, chunk: 2, assets: [{ uri, name: original }] });
    assert.equal(await pick(Buffer.byteLength(text)), text);
    assert.deepEqual(calls.modes, ['r']);
    assert.deepEqual(calls.events, ['close', 'delete']);
    assert.deepEqual(calls.deleted, [uri]);
  }
});

test('limits reads to the byte budget and a one-byte EOF probe', async () => {
  for (const limit of [32 * 1024, 1024 * 1024]) {
    const { pick, calls } = fixture({ bytes: 'x'.repeat(limit) });
    assert.equal((await pick(limit)).length, limit);
    assert.equal(calls.requests.reduce((a, b) => a + b, 0), limit + 1);
    assert.equal(calls.requests.at(-1), 1);
    assert.deepEqual(calls.deleted, [copy]);
  }
});

test('rejects empty, unknown, oversized and inconsistent sizes before opening, with cleanup', async () => {
  for (const size of [0, undefined, null, -1, NaN, Infinity, 1.5, 3, 5]) {
    const { pick, calls } = fixture({ stat: () => size });
    await assert.rejects(pick(4));
    assert.deepEqual(calls.modes, []);
    assert.deepEqual(calls.deleted, [copy]);
  }
  const { pick, calls } = fixture({ bytes: '🌕' });
  await assert.rejects(pick(3), /limit/);
  assert.deepEqual(calls.deleted, [copy]);
});

test('accepts absent provider size only with a valid local size and descriptor', async () => {
  for (const size of [null, undefined, 0, -1, 1.5, 1, 4]) {
    const { pick, calls } = fixture({ assets: [{ uri: copy, size }] });
    if (size == null) {
      assert.equal(await pick(3), '{}');
    } else {
      await assert.rejects(pick(3));
      assert.deepEqual(calls.modes, []);
    }
    assert.deepEqual(calls.deleted, [copy]);
  }
});

test('refuses invalid UTF-8 instead of replacing or truncating it', async () => {
  for (const invalid of [[0x80], [0xc0, 0xaf], [0xed, 0xa0, 0x80], [0xf4, 0x90, 0x80, 0x80], [0xe2, 0x82]]) {
    const { pick, calls } = fixture({ bytes: [123, 125, ...invalid] });
    await assert.rejects(pick(12), /UTF-8/);
    assert.deepEqual(calls.events, ['close', 'delete']);
  }
});

test('strict decoding also works with a missing or non-fatal runtime decoder', async () => {
  const text = '\uFEFF' + 'x'.repeat(4092) + '🌕%41%00é☃\r\n';
  for (const decoder of [undefined, class extends TextDecoder { constructor() { super(); } }]) {
    const { pick, calls } = fixture({ decoder, bytes: text });
    assert.equal(await pick(8192), text);
    assert.deepEqual(calls.deleted, [copy]);
    for (const bytes of [[0xc0, 0x80], [0xed, 0xa0, 0x80], [0xf0, 0x90]]) {
      const bad = fixture({ decoder, bytes });
      await assert.rejects(bad.pick(4), /UTF-8/);
      assert.deepEqual(bad.calls.deleted, [copy]);
    }
  }
});

test('rejects truncation, growth and a padded short read, closing and removing each copy', async () => {
  for (const options of [{ bytes: '{' }, { bytes: '{}extra' }, { offset: 1 }, { handleSize: () => null }]) {
    const { pick, calls } = fixture({
      assets: [{ uri: copy }], stat: () => 2, handleSize: () => 2, ...options,
    });
    await assert.rejects(pick(2));
    assert.ok(calls.requests.reduce((a, b) => a + b, 0) <= 3);
    assert.deepEqual(calls.events, ['close', 'delete']);
  }
});

test('cleans up before a caller can discard a stale success or failure', async () => {
  for (const fail of [false, true]) {
    const started = Promise.withResolvers();
    const resume = Promise.withResolvers();
    const { pick, calls } = fixture({ onRead: async () => {
      started.resolve();
      await resume.promise;
      if (fail) nativeError();
    } });
    let stale = false;
    const result = pick(2).then(text => stale ? undefined : text);
    await started.promise;
    assert.deepEqual(calls.events, []);
    stale = true;
    resume.resolve();
    if (fail) await assert.rejects(result);
    else assert.equal(await result, undefined);
    assert.deepEqual(calls.events, ['close', 'delete']);
    assert.deepEqual(calls.deleted, [copy]);
  }
});

test('native failures are sanitized and cleanup still runs, including when close fails', async () => {
  for (const fail of ['stat', 'open', 'read', 'close', 'delete']) {
    const { pick, calls } = fixture({ fail, stat: fail === 'stat' ? nativeError : undefined });
    await assert.rejects(pick(2), error => !/private|file:\/\//.test(error.message));
    assert.deepEqual(calls.events, ['stat', 'open'].includes(fail) ? ['delete'] : ['close', 'delete']);
    assert.deepEqual(calls.deleted, [copy]);
  }
});

test('never opens or deletes originals, provider URIs, siblings, nested or ambiguous paths', async () => {
  for (const uri of [
    original, 'content://provider/document/123', undefined, android, android + 'DocumentPicker/',
    android + 'DocumentPicker/record.json', copy.replace('DocumentPicker/', 'DocumentPicker-old/'),
    copy.replace('DocumentPicker/', 'DocumentPicker/../'), copy.replace('DocumentPicker/', 'DocumentPicker/sub/'),
    copy.replace('file:///', 'file://host/'), copy + '/file', copy + '?foo', copy + '#x',
    copy + '%2Ffoo', copy + '%252f', copy + '%00', copy + '%5Cfoo', copy + '%2e%2e', copy + '%zz',
  ]) {
    const { pick, calls } = fixture({ assets: [{ uri }] });
    await assert.rejects(pick(5));
    assert.deepEqual(calls.paths, []);
    assert.deepEqual(calls.deleted, []);
  }
});

test('refuses a redirected file or directory and rechecks the path after reading', async () => {
  for (const options of [{ resolved: original }, { directory: true }, {}]) {
    options.onRead = () => { options.directory = true; };
    const { pick, calls } = fixture(options);
    await assert.rejects(pick(5));
    assert.deepEqual(calls.deleted, []);
  }
});

test('unexpected multiple results clean only verified copies once, even after a deletion error', async () => {
  for (const fail of [undefined, 'delete']) {
    const assets = [copy, original, other, copy].map(uri => ({ uri }));
    const { pick, calls } = fixture({ assets, fail });
    await assert.rejects(pick(3));
    assert.deepEqual(calls.modes, []);
    assert.deepEqual(calls.deleted, [copy, other]);
  }
});
