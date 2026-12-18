// Desktop build: the reviewer is the application itself. Every decision about
// what a transaction does is made in Rust, by the same crates the command-line
// tool uses; this file only carries the question across and brings the answer
// back. There is no decoding in this window.
const invoke = window.__TAURI__.core.invoke;

async function review(json, chainId, version) {
  try {
    return await invoke("review_transaction", {
      jsonText: json,
      chainId: chainId || 0,
      version,
    });
  } catch (e) {
    return { ok: false, message: String(e) };
  }
}

async function checkPayments(plan, record) {
  try {
    return await invoke("check_payments", { plan, record });
  } catch (error) {
    return { ok: false, severity: "refused", message: String(error) };
  }
}

/** Show the native build version alongside the public product name. */
async function describeBuild() {
  const line = document.getElementById("version-line");
  if (!line) return;
  try {
    const info = await invoke("build_info");
    line.textContent = `Taldoko desktop ${info.version} · The app runs the Rust reviewer on this computer.`;
  } catch {
    line.textContent = "Taldoko desktop · The app runs the Rust reviewer on this computer.";
  }
}
