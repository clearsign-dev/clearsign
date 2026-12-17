export type ReviewSeverity = 'clear' | 'warning' | 'blind' | 'critical' | 'refused';

export type ReviewFinding = {
  number: number;
  severity: string;
  code: string;
  message: string;
};

export type ReviewSection = {
  title: string;
  fields: [string, string][];
};

export type ReviewResponse = {
  apiVersion: number;
  ok: boolean;
  severity: ReviewSeverity;
  message?: string;
  hash?: string;
  hashConfirmed?: boolean;
  domain?: string;
  domainSource?: string;
  chainIdSource?: string;
  chainBound?: boolean;
  sections?: ReviewSection[];
  findings?: ReviewFinding[];
  mustAcknowledge?: { number: number; code: string }[];
  text?: string;
};

export type Payment = { recipient: string; token: string; amount: string };
export type PaymentChange = { field: string; before: string; after: string };
export type PaymentReport = {
  apiVersion: 1;
  ok: true;
  chainId: string;
  candidate: ReviewResponse;
  changes: PaymentChange[];
  payments: Payment[];
};

export const MAX_PLAN_BYTES = 32 * 1024;
export const MAX_RECORD_BYTES = 1024 * 1024;

export function exceedsU64(value: string): boolean {
  const normalized = value.replace(/^0+(?=[0-9])/, '');
  const maximum = '18446744073709551615';
  return normalized.length > maximum.length ||
    (normalized.length === maximum.length && normalized > maximum);
}

// The native module receives the original text. Do not parse the payment list
// in JS, which would round identifiers and discard repeated keys.
export function checkText(text: string, limit: number): void {
  if (text.length > limit) throw Error('Input exceeds ' + limit / 1024 + ' KiB.');
  let bytes = 0;
  for (const character of text) {
    const n = character.codePointAt(0)!;
    if (n >= 0xd800 && n <= 0xdfff) throw Error('Use valid Unicode text.');
    bytes += n <= 0x7f ? 1 : n <= 0x7ff ? 2 : n <= 0xffff ? 3 : 4;
    if (bytes > limit) throw Error('Input exceeds ' + limit / 1024 + ' KiB.');
  }
}

const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value);
const text = (value: unknown): value is string => typeof value === 'string' && value.length > 0;
const address = (value: unknown) => text(value) && /^0x[\da-fA-F]{40}$/.test(value);
const receiptLevels = ['INFO', 'WARNING', 'BLIND', 'CRITICAL'];

// A truncated or inconsistent native reply must never turn into a reassuring
// result. Rust is the only source of verdicts, changes and acknowledgement IDs.
export function isReviewResponse(value: unknown): value is ReviewResponse {
  if (!object(value) || value.apiVersion !== 1) return false;
  if (value.ok === false) {
    return value.severity === 'refused' && text(value.message) &&
      Object.keys(value).every(k => ['apiVersion', 'ok', 'severity', 'message'].includes(k));
  }
  if (value.ok !== true || !text(value.hash) || !/^0x[a-f0-9]{64}$/.test(value.hash) ||
      typeof value.hashConfirmed !== 'boolean' || value.message !== undefined ||
      !(value.domain === 'v1.1.x' && value.chainBound === false ||
        value.domain === 'v1.3.0 or later' && value.chainBound === true) ||
      !Array.isArray(value.sections) || !value.sections.length ||
      !value.sections.every(s => object(s) && text(s.title) && Array.isArray(s.fields) &&
        s.fields.every(f => Array.isArray(f) && f.length === 2 && f.every(v => typeof v === 'string')))) {
    return false;
  }
  const { findings = [], mustAcknowledge = [] } = value;
  if (!Array.isArray(findings) || !Array.isArray(mustAcknowledge)) return false;
  let level = 0;
  let next = 0;
  for (const [i, item] of findings.entries()) {
    if (!object(item) || item.number !== i + 1 || !text(item.message) ||
        !text(item.code) || !text(item.severity)) return false;
    const rank = receiptLevels.indexOf(item.severity);
    if (rank < 0) return false;
    level = Math.max(level, rank);
    if (rank >= 2) {
      const required = mustAcknowledge[next++];
      if (!object(required) || required.number !== item.number || required.code !== item.code) return false;
    }
  }
  return mustAcknowledge.length === next &&
    value.severity === ['clear', 'warning', 'blind', 'critical'][level];
}

export function readPaymentReport(response: string): PaymentReport {
  const value: unknown = JSON.parse(response);
  if (isReviewResponse(value) && !value.ok) throw Error(value.message);
  if (!object(value) || value.apiVersion !== 1 || value.ok !== true ||
      !text(value.chainId) || !/^[1-9]\d*$/.test(value.chainId) || exceedsU64(value.chainId) ||
      !isReviewResponse(value.candidate) || !value.candidate.ok || value.candidate.chainBound !== true ||
      !Array.isArray(value.changes) || value.changes.length > 99 ||
      !value.changes.every(c => object(c) && text(c.field) && text(c.before) && text(c.after)) ||
      !Array.isArray(value.payments) || !value.payments.length || value.payments.length > 32 ||
      !value.payments.every(p => object(p) && address(p.token) && address(p.recipient) &&
        text(p.amount) && /^[1-9]\d*$/.test(p.amount))) {
    throw Error('Incomplete or unsupported payment review. Stop here.');
  }
  return value as PaymentReport;
}
