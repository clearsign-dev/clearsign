#!/usr/bin/env bash
# Replay one bounded public Ethereum page per Safe. Usage: $0 [outdir]
set -euo pipefail
if (( $# > 1 )); then echo "usage: against-real-transactions.sh [outdir]" >&2; exit 2; fi
here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cs="$here/../target/release/clearsign"
[[ -f "$cs" && -x "$cs" ]] || { echo "build it first: cargo build --release -p clearsign-cli" >&2; exit 2; }

# Keep network data out of shell expansions and review only this run's records.
exec python3 -I -B -S - "$cs" "${1:-/tmp/clearsign-real}" <<'PY'
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

CLI, OUTPUT = sys.argv[1:]
BASE = "https://api.safe.global/tx-service/eth/api/v1/safes"
SAFES = (
    ("0x1Db92e2EeBC8E0c075a02BeA49a2935BcD2dFCF4", "1.1.x"),
    ("0xA7A93fd0a276fc1C0197a5B5623eD117786eeD06", "1.1.x"),
    ("0xe1ab8c08294F8ee707D4eFa458eaB8BbEeB09215", "1.1.x"),
    ("0x2ebF891f4718EB8367013d8D975a1E5Afcae277F", "1.3.0+"),
    ("0x6F4565c9D673DBDD379ABa0b13f8088d1AF3Bb0C", "1.3.0+"),
    ("0xc3350595eD42EbE94556277bc77D257c76065291", "1.3.0+"),
)
PAGE_LIMIT = 16 * 1024 * 1024
RECORD_LIMIT = 1024 * 1024  # clearsign_safe_json::MAX_RECORD_BYTES
LIMIT = 100


class ReplayError(Exception):
    pass


def fetch(safe):
    # -q must be first to ignore .curlrc. A 3xx can exit zero even with
    # --fail, so check the HTTP code separately from the transport result.
    cmd = ["curl", "-q", "--silent", "--fail", "--proto", "=https", "--no-location",
           "--max-redirs", "0", "--connect-timeout", "15", "--max-time", "120",
           "--max-filesize", str(PAGE_LIMIT), "--write-out", "\n%{http_code}",
           f"{BASE}/{safe}/multisig-transactions/?limit={LIMIT}"]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        # Bound even a chunked response on older curl. Allow four bytes for
        # curl's status trailer and probe one byte beyond that.
        data = proc.stdout.read(PAGE_LIMIT + 5)
        if len(data) > PAGE_LIMIT + 4:
            proc.kill()
            raise ReplayError("response exceeds 16 MiB")
        code = proc.wait()
    body, sep, status = data.rpartition(b"\n")
    if sep and re.fullmatch(rb"[1-5][0-9]{2}", status) and status != b"200":
        raise ReplayError(f"HTTP {status.decode()} from Safe")
    if code == 63:  # CURLE_FILESIZE_EXCEEDED
        raise ReplayError("response exceeds 16 MiB")
    if code or not sep or status != b"200":
        raise ReplayError(f"fetch failed (curl exit {code}, expected HTTP 200)")
    return body


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ReplayError("duplicate JSON key")
    return obj


def invalid_number(_):
    raise ReplayError("invalid JSON number")


def records(body, safe, seen):
    # Reject ambiguous data before normalizing it for the CLI. In particular
    # the CLI would unwrap a second 'results' array inside a transaction.
    page = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_constant=invalid_number)
    items = page.get("results") if isinstance(page, dict) else None
    if not isinstance(items, list) or not 1 <= len(items) <= LIMIT:
        raise ReplayError("expected 1 to 100 transactions in results")
    checked = []
    for item in items:
        if not isinstance(item, dict) or "results" in item:
            raise ReplayError("invalid transaction object")
        address = item.get("safe")
        if not isinstance(address, str) or address.lower() != safe.lower():
            raise ReplayError("transaction does not belong to the requested Safe")
        digest = item.get("safeTxHash")
        if not isinstance(digest, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", digest):
            raise ReplayError("invalid safeTxHash")
        digest = digest.lower()
        if digest in seen:
            raise ReplayError("duplicate safeTxHash")
        seen.add(digest)
        record = json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        if len(record) > RECORD_LIMIT:
            raise ReplayError("transaction exceeds the 1 MiB reviewer limit")
        checked.append((digest, record))
    return checked


def review(folder, digest, record, version):
    path = folder / (digest + ".json")
    with path.open("xb") as f:
        f.write(record)
    result = subprocess.run([CLI, "safe-json", str(path), "--chain-id", "1", "--safe-version", version],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    # Only successful review exits and one exact stdout confirmation qualify.
    # A refusal, stderr, a substring or an echoed input cannot prove agreement.
    proof = b"Hash in the file ................. matches the one computed here, " + digest.encode()
    lines = result.stdout.split(b"\n")
    if (result.returncode not in (0, 2, 3)
            or [line for line in lines if line.startswith(b"Hash in the file")] != [proof]):
        raise ReplayError(f"{digest} has no confirmed hash agreement (reviewer exit {result.returncode})")
    with path.with_suffix(".json.out").open("xb") as f:
        f.write(result.stdout)
    findings = sorted(set(re.findall(rb"^\[CRITICAL\] [0-9]+:([A-Z0-9_]+) - ", result.stdout, re.M)))
    return result.returncode, [code.decode() for code in findings]


def replay(folder):
    tx = folder / "tx"
    tx.mkdir()
    seen, rows = set(), []
    counts, findings = Counter(), Counter()
    for safe, version in SAFES:
        print(f"== {safe}  (mainnet, Safe {version})", file=sys.stderr)
        for digest, record in records(fetch(safe), safe, seen):
            code, codes = review(tx, digest, record, version)
            counts[version, code] += 1
            findings.update(codes)
            rows.append((safe, version, code, "agree", ",".join(codes) or "-"))
    if not rows or len(seen) != len(rows):
        raise ReplayError("incomplete replay")
    # Publish the five-column summary only after all six pages passed.
    with (folder / "rows.tsv").open("x", encoding="ascii") as summary:
        for row in rows:
            print(*row, sep="\t", file=summary)
    return len(seen), counts, findings


def main():
    os.umask(0o077)
    out = Path(OUTPUT).absolute()
    out.mkdir(parents=True, exist_ok=True)
    if out.is_symlink():
        raise ReplayError("output directory must not be a symlink")
    folder = Path(tempfile.mkdtemp(prefix="replay-", dir=out))
    try:
        total, counts, findings = replay(folder)
    except BaseException:
        shutil.rmtree(folder)
        raise

    confirmed = sum(counts.values())
    print(f"\n==================== {total} real transactions ====================")
    for code, label in ((0, "INFO, WARNING or none"), (2, "BLIND"), (3, "CRITICAL")):
        print(f"  exit {code}  {label:.<28} {sum(n for (_, c), n in counts.items() if c == code)}")
    print(f"\n  hash agrees with Safe ........... {confirmed}")
    print(f"  hash DISAGREES .................. {total - confirmed}")
    print("\nCRITICAL findings by code:")
    for name, n in findings.most_common():
        print(f"  {n:4} {name}")
    print("\nBy Safe version:")
    for version in ("1.1.x", "1.3.0+"):
        n = sum(counts[version, c] for c in (0, 2, 3))
        print(f"  Safe {version:8} {n:3} transactions: {counts[version, 3]:3} CRITICAL, "
              f"{counts[version, 0]:3} exit 0")
    print(f"\nResults in output directory: {folder.name}/")


try:
    main()
except ReplayError as error:
    sys.exit(f"Replay failed: {error}")
except (ValueError, RecursionError):
    sys.exit("Replay failed: malformed or excessively nested JSON")
except subprocess.TimeoutExpired:
    sys.exit("Replay failed: reviewer timed out")
except OSError as error:
    sys.exit(f"Replay failed: local file or command error ({error.strerror})")
PY
