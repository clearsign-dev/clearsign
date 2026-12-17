import { setTimeout as sleep } from 'node:timers/promises';

// Only the existing Windows pre-session wait gets a cold-start allowance.
const budgetMs = 60_000;

async function sample(request, timeoutMs) {
  try {
    const response = await request(timeoutMs);
    if (!response.ok) {
      const code = response.status;
      return Number.isInteger(code) && code >= 100 && code <= 599 ? 'http-' + code : 'http-error';
    }
    const value = (await response.json())?.webSocketDebuggerUrl;
    return typeof value === 'string' && value.trim() ? 'ready' : 'missing-field';
  } catch (error) {
    if (error?.name === 'TimeoutError' || error?.name === 'AbortError') return 'request-timeout';
    if (error?.name === 'SyntaxError') return 'invalid-json';
    if (error?.cause?.code === 'ECONNREFUSED') return 'refused';
    if (error?.cause?.code === 'ECONNRESET') return 'reset';
    return 'transport-error';
  }
}

export async function waitForWebView(request, checkRunning, {
  now = () => performance.now(), pause = sleep,
} = {}) {
  const start = now();
  const remaining = () => start + budgetMs - now();
  const counts = new Map();
  let attempts = 0;
  let last = 'none';
  const summary = () => [
    'elapsedMs=' + Math.round(now() - start), 'attempts=' + attempts, 'last=' + last,
    ...Array.from(counts, ([kind, count]) => kind + '=' + count),
  ].join(' ');

  for (;;) {
    checkRunning();
    const timeout = Math.min(2_000, Math.floor(remaining()));
    if (timeout <= 0) break;
    attempts++;
    last = await sample(request, timeout);
    checkRunning();
    if (last === 'ready' && remaining() <= 0) last = 'late-ready';
    counts.set(last, (counts.get(last) ?? 0) + 1);
    if (last === 'ready') return summary();
    const delay = Math.min(200, remaining());
    if (delay <= 0) break;
    await pause(delay);
  }
  throw new Error('Timed out: installed WebView2 startup (' + summary() + ')');
}
