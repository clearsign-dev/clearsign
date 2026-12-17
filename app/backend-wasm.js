// Standalone build: the reviewer travels with the page, compiled to WebAssembly
// from the same Rust the desktop application runs natively.
const WASM_BASE64 = "__WASM_BASE64__";

function bytesFromBase64(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

const { instance } = await WebAssembly.instantiate(bytesFromBase64(WASM_BASE64), {});
const { cs_alloc, cs_free, cs_review, cs_payments, memory } = instance.exports;

// Each allocation or call can grow memory. Never retain a view across them.
function callReviewer(fn, inputs, ...options) {
  const buffers = [];
  try {
    for (const text of inputs) {
      const bytes = new TextEncoder().encode(text);
      const ptr = cs_alloc(bytes.length);
      if (!ptr) throw new Error("Out of memory");
      buffers.push([ptr, bytes.length]);
      new Uint8Array(memory.buffer, ptr, bytes.length).set(bytes);
    }
    const out = fn(...buffers.flat(), ...options);
    if (!out) throw new Error("The reviewer could not answer");
    const len = new DataView(memory.buffer).getUint32(out, true);
    buffers.push([out, len + 4]);
    return new TextDecoder("utf-8", { fatal: true }).decode(new Uint8Array(memory.buffer, out + 4, len));
  } finally {
    for (const [ptr, len] of buffers) cs_free(ptr, len);
  }
}

async function review(json, chainId, version) {
  return JSON.parse(callReviewer(cs_review, [json], BigInt(chainId || 0), version));
}

async function checkPayments(plan, record) {
  const reply = callReviewer(cs_payments, [plan, record]);
  // Only on Rust's compact response, never on either input. Preserve the u64
  // token before JSON.parse can round it, including on older WebViews.
  return JSON.parse(reply.replace(/([,{]"chainId":)(\d+)(?=[,}])/, '$1"$2"'));
}

/** What this build is, for the line at the foot of the window. */
function describeBuild() {
  const line = document.getElementById("version-line");
  if (line) line.textContent = "Standalone page — the reviewer travels with it, compiled to WebAssembly from the same Rust the application runs.";
}
