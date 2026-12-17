// Included in both builds. Keep file reads independent so the two files can
// finish in either order. A newer selection or edit supersedes its own read.
const ENS = __PAYMENT_EXAMPLE__;
const planInput = { id: "plan", label: "Payment list", max: MAX_PLAN_BYTES, limit: "32 KiB" };
const recordInput = { id: "record", label: "Safe proposal", max: MAX_RECORD_BYTES, limit: "1 MiB" };
const paymentInputs = [planInput, recordInput];

function updatePaymentInputs() {
  const showingDemo = planInput.demo && recordInput.demo;
  $("payment-demo").hidden = !showingDemo;
  $("review").disabled = paymentInputs.some(input => input.pending);
  for (const input of paymentInputs) {
    const source = input.pending ? "Reading…" : input.source || "UTF-8 JSON";
    $(input.id + "-source").textContent = source + " · " + input.limit + " limit";
  }
}

function setPaymentInput(input, text = "", source = "", demo = false) {
  input.pending = null;
  input.source = source;
  input.demo = demo;
  input.area.value = text;
  // Textareas normalize line breaks. Until edited, pass the original UTF-8
  // text (including CRLF, whitespace and duplicate keys) to Rust verbatim.
  input.raw = text;
  input.shown = input.area.value;
}

function clearPayments() {
  for (const input of paymentInputs) setPaymentInput(input);
  updatePaymentInputs();
}

async function readPaymentFile(input, files) {
  if (mode !== "payments" || !files?.length) return;
  invalidate();
  setPaymentInput(input);
  const request = Symbol();
  input.pending = request;
  updatePaymentInputs();
  try {
    if (files.length !== 1) throw new Error("Choose one file for this field.");
    const file = files[0];
    if (file.size > input.max) throw new Error(input.label + " exceeds the " + input.limit + " limit.");
    const bytes = await file.arrayBuffer();
    if (input.pending !== request) return;
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    setPaymentInput(input, text, file.name);
  } catch (error) {
    if (input.pending !== request) return;
    input.pending = null;
    render({ ok: false, message: input.label + " file could not be read. " + error.message });
  } finally {
    updatePaymentInputs();
  }
}

for (const input of paymentInputs) {
  const area = input.area = $("payment-" + input.id);
  const picker = $("payment-" + input.id + "-file");
  $("pick-" + input.id).addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    const files = Array.from(picker.files);
    picker.value = "";
    readPaymentFile(input, files);
  });
  for (const event of ["dragenter", "dragover", "dragleave", "drop"]) {
    area.addEventListener(event, e => {
      e.preventDefault();
      area.classList.toggle("dropping", event === "dragenter" || event === "dragover");
      if (event === "drop") readPaymentFile(input, e.dataTransfer?.files);
    });
  }
  for (const event of ["input", "change"]) {
    area.addEventListener(event, () => {
      invalidate();
      input.pending = null;
      input.raw = input.shown = null;
      input.demo = false;
      input.source = "";
      updatePaymentInputs();
    });
  }
}
clearPayments();

function loadPaymentDemo(changed) {
  invalidate();
  setPaymentInput(planInput, changed ? ENS.changed : ENS.plan, "ENS demo list", true);
  setPaymentInput(recordInput, ENS.record, "ENS public proposal", true);
  $("demo-note").textContent = changed
    ? "One digit in the first list recipient was changed. The proposal is original."
    : "The list was reconstructed from this proposal. It provides no independent approval.";
  $("toggle-recipient").textContent = changed ? "Use matching list" : "Change one recipient";
  updatePaymentInputs();
  run();
}
$("toggle-recipient").addEventListener("click", () => loadPaymentDemo(planInput.raw === ENS.plan));

function paymentText(input) {
  const text = input.shown === input.area.value ? input.raw : input.area.value;
  if (text.length > input.max || new TextEncoder().encode(text).length > input.max) {
    throw new Error(input.label + " exceeds the " + input.limit + " limit.");
  }
  if (!text.trim()) throw new Error("Supply both the payment list and the Safe proposal.");
  if (/[\uD800-\uDFFF]/u.test(text)) throw new Error(input.label + " contains invalid Unicode.");
  return text;
}

async function runPayments(mine) {
  if (paymentInputs.some(input => input.pending)) return;
  try {
    const plan = paymentText(planInput);
    const record = paymentText(recordInput);
    $("out").replaceChildren(el("p", "working", "Comparing payments locally…"));
    const report = await checkPayments(plan, record);
    if (mine !== generation) return;
    if (!report.ok) {
      render(report);
      return;
    }
    if (!report.candidate?.ok || !Array.isArray(report.changes) || !Array.isArray(report.payments)
        || typeof report.chainId !== "string" || !/^[1-9][0-9]*$/.test(report.chainId)) {
      throw new Error("Incomplete payment review. Check the application build.");
    }
    render(report.candidate, { payment: report });
    lastResult = report.candidate;
    lastPayment = report;
  } catch (error) {
    if (mine === generation) render({ ok: false, message: String(error.message || error) });
  } finally {
    if (mine === generation) showResult();
  }
}

function paymentSummary(report) {
  const count = report.changes.length;
  const rows = report.payments.length;
  const demo = paymentInputs.some(input => input.demo) ? "ENS demo · " : "";
  return [
    count ? count + (count === 1 ? " difference" : " differences") + " · Do not sign" : "No differences",
    demo + "Chain " + report.chainId + " · " + rows + (rows === 1 ? " payment" : " payments"),
  ];
}

// Keep the complete address selectable, highlighting just the differing
// digits even when EIP-55 capitalization changes elsewhere.
function changeValue(value, other) {
  const cell = el("dd");
  if (/^0x[0-9a-f]{40}$/i.test(value) && /^0x[0-9a-f]{40}$/i.test(other)) {
    for (let i = 0; i < value.length; i++) {
      const same = value[i].toLowerCase() === other[i].toLowerCase();
      cell.append(same ? value[i] : el("mark", null, value[i]));
    }
  } else {
    cell.textContent = value;
  }
  return cell;
}

function paymentDifferences(report) {
  const list = el("ol", "payment-diff");
  for (const { field, before, after } of report.changes) {
    const item = el("li");
    const values = el("dl", "payment-values");
    values.append(el("dt", null, "Payment list"), changeValue(before, after),
                  el("dt", null, "Safe proposal"), changeValue(after, before));
    item.append(el("h4", null, field), values);
    list.append(item);
  }
  return list;
}

function proposedPayments(payments) {
  const details = el("details", "payment-details");
  const list = el("ol", "payment-rows");
  payments.forEach(({ token, recipient, amount }, index) => {
    const item = el("li");
    const values = el("dl", "payment-values");
    for (const [label, value] of [["Token", token], ["Recipient", recipient], ["Raw amount", amount]]) {
      values.append(el("dt", null, label), el("dd", null, value));
    }
    item.append(el("strong", null, "Payment " + (index + 1)), values);
    list.append(item);
  });
  details.append(el("summary", null, "All proposed payments in order"), list);
  return details;
}
