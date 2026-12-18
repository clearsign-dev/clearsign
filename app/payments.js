// Included in both builds.
const ENS = __PAYMENT_EXAMPLE__;
function paymentInput(id, label, max, limit) {
  const input = draft("payment-" + id, label, max, limit);
  input.sourceNote = $(id + "-source");
  const picker = $("payment-" + id + "-file");
  $("pick-" + id).addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    const files = Array.from(picker.files);
    picker.value = "";
    readFileInto(input, files);
  });
  return input;
}

const planInput = paymentInput("plan", "Payment list", MAX_PLAN_BYTES, "32 KiB");
const recordInput = paymentInput("record", "Safe proposal", MAX_RECORD_BYTES, "1 MiB");
const paymentInputs = [planInput, recordInput];

function updatePaymentInputs() {
  $("payment-demo").hidden = !(planInput.demo && recordInput.demo) || paymentInputs.some(blocked);
  for (const input of paymentInputs) {
    const source = input.pending ? "Reading…" : input.source || "UTF-8 JSON";
    const note = source + " · " + input.limit + " limit";
    if (input.sourceNote.textContent !== note) input.sourceNote.textContent = note;
  }
}

function clearPayments() {
  for (const input of paymentInputs) setDraft(input, "");
  updateInputs();
}

function loadPaymentDemo(changed) {
  invalidate();
  setDraft(planInput, changed ? ENS.changed : ENS.plan, "ENS demo list", true);
  setDraft(recordInput, ENS.record, "ENS public proposal", true);
  $("demo-note").textContent = changed
    ? "We changed the last digit of the first recipient’s address on the list. The public proposal is unchanged."
    : "We built this list from the proposal itself. A match here gives no independent approval.";
  $("toggle-recipient").textContent = changed ? "Use matching list" : "Change one recipient";
  updateInputs();
  run();
}
$("toggle-recipient").addEventListener("click", () => loadPaymentDemo(planInput.raw === ENS.plan));

function paymentText(input) {
  const text = input.shown === input.area.value && input.raw !== undefined ? input.raw : input.area.value;
  if (text.length > input.max || new TextEncoder().encode(text).length > input.max) {
    throw new Error(input.label + " exceeds the " + input.limit + " limit.");
  }
  if (!text.trim()) throw new Error("Supply both the payment list and the Safe proposal.");
  if (/[\uD800-\uDFFF]/u.test(text)) throw new Error(input.label + " contains invalid Unicode.");
  return text;
}

async function runPayments(mine) {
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
