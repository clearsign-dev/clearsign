import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

const reportPath = process.argv[2];
const result = reportPath
  ? { stdout: readFileSync(reportPath, 'utf8'), status: 0 }
  : spawnSync('npm', ['audit', '--omit=dev', '--json'], {
      cwd: new URL('..', import.meta.url),
      encoding: 'utf8',
    });

if (result.status !== 0) {
  process.stderr.write(result.stderr || result.error?.message || 'npm audit failed\n');
  if (result.stdout) process.stderr.write(result.stdout);
  process.exit(1);
}

let report;
try {
  report = JSON.parse(result.stdout);
} catch {
  process.stderr.write('npm audit did not return valid JSON\n');
  process.exit(1);
}

const vulnerabilities = report?.vulnerabilities;
if (
  report?.error ||
  report?.metadata?.vulnerabilities?.total !== 0 ||
  !vulnerabilities ||
  typeof vulnerabilities !== 'object' ||
  Array.isArray(vulnerabilities) ||
  Object.keys(vulnerabilities).length !== 0
) {
  process.stderr.write(result.stdout);
  process.stderr.write('\nExpected a clean mobile dependency audit.\n');
  process.exit(1);
}

process.stdout.write('No mobile production dependency vulnerabilities found.\n');
