#!/usr/bin/env python3
"""Boot seL4 + Linux under QEMU and check the signer and VMM serial records."""
import os
import pathlib
import re
import select
import subprocess
import sys
import time

BUILD = pathlib.Path.home() / ".cache/osproject/sel4/build-linux-signer"
LOG = pathlib.Path(__file__).resolve().parent / "serial.log"
EXPECTED_HASH = b"0xa62b640da6d5c542052b0aa17fd0a8a549d0a02b48e2e5a0ec06aba49b47df2d"
START = b"GUEST|DEMO|starting"
PLAN_EXIT = b"GUEST|PLAN_EXIT=3"
CRITICAL = b"SIGNER|review written for the Linux compartment (severity code 4)"
# signer_request.c and the VMM console relay each supply one GUEST| prefix.
ATTEMPT = (b"GUEST|GUEST|Linux kernel granted a writable mapping of the review region. "
           b"Writing 'no risk' now...")
BLOCKED = b"VMM|blocked guest write to signer review region"
SUSPENDED = b"VMM|guest vCPU suspended after review write"
ACTIVE = b"VMM|event loop active after guest suspension"
FAILURES = (b"ISOLATION FAILURE", b"TAMPER_EXIT=", b"DEMO|finished", b"Kernel panic",
            b"Reply object already has unexecuted reply", b"microkit_vcpu_stop: error")


def records(buf):
    """Only LF and CRLF terminate records. Leave an incomplete tail pending."""
    return bytes(buf).replace(b"\r\n", b"\n").split(b"\n")[:-1]


def monitor_returned(text):
    """Require the terminal fault and a fresh trip through the VMM receive loop."""
    sequence = (ATTEMPT, BLOCKED, SUSPENDED, ACTIVE)
    if any(text.count(marker) != 1 for marker in sequence):
        return False
    attempt, block, stop, active = map(text.index, sequence)
    return attempt < block < stop < active


def validate_serial(buf):
    """Check one completed transcript without booting a guest or writing a log."""
    if not buf.endswith(b"\n"):
        raise ValueError("Truncated serial record")
    if any(marker in buf for marker in FAILURES):
        raise ValueError("Guest failure, VMM error or unexpected continuation")
    text = records(buf)
    if not monitor_returned(text):
        raise ValueError("Missing or repeated VMM fault, suspension or return to receive")
    if any(b"GUEST|" in line for line in text[text.index(BLOCKED) + 1:]):
        raise ValueError("Guest output after terminal fault")

    # Each signer review ends with its own severity. A CRITICAL plan cannot
    # supply a missing CRITICAL verdict for the Safe transaction or vice versa.
    summaries = [i for i, line in enumerate(text) if line.startswith(b"SIGNER|review written")]
    if len(summaries) != 2 or any(text[i] != CRITICAL for i in summaries):
        raise ValueError("Expected two CRITICAL signer reports")
    safe_end, plan_end = summaries
    if not (text.count(START) == text.count(PLAN_EXIT) == text.count(ATTEMPT) == 1
            and text.index(START) < safe_end < plan_end < text.index(PLAN_EXIT) < text.index(ATTEMPT)):
        raise ValueError("Unexpected demo sequence")

    # The relay prefixes guest copies of the reviews with GUEST|. Only the
    # signer's own complete, printable ASCII records can supply review evidence.
    if any(b"GUEST|" in line or not re.fullmatch(rb"[ -~]+", line)
           for line in text if line.startswith(b"SIGNER|")):
        raise ValueError("Mixed or malformed signer record")
    safe = text[text.index(START) + 1:safe_end]
    hash_row = re.compile(rb"SIGNER\|REVIEW\|Safe transaction hash \.+ (0x[0-9a-f]{64})")
    trusted_review = [match[1] for line in safe if (match := hash_row.fullmatch(line))]
    if not (len(trusted_review) == 1 and EXPECTED_HASH in trusted_review):
        raise ValueError("Missing or wrong signer Safe transaction hash")
    plan = text[safe_end + 1:plan_end]
    finding = re.compile(rb'SIGNER\|REVIEW\|  \[CRITICAL\] [0-9]+:SECRET_EGRESS: .*"notes-backup\.example"\.')
    refusal = b"SIGNER|REVIEW|DO NOT APPROVE unless you intend every CRITICAL item above."
    if not (any(finding.fullmatch(line) for line in plan) and refusal in plan):
        raise ValueError("Missing signer refusal of the injected plan")

    if not (any(re.fullmatch(rb"GUEST\|HM_MAPS=[1-9][0-9]*", line) for line in safe)
            and b"GUEST|fatal allocator error: detected write after free" in safe
            and b"GUEST|WAF_EXIT=134" in safe):
        raise ValueError("Missing hardened_malloc evidence")


def capture(proc, buf):
    def wait_for(condition, timeout):
        end = time.monotonic() + timeout
        while True:
            if any(marker in buf for marker in FAILURES):
                raise ValueError("Guest failure, VMM error or unexpected continuation")
            if condition is not None and condition(records(buf)):
                return
            remaining = end - time.monotonic()
            if remaining <= 0:
                if condition is None:
                    return
                raise ValueError("Timed out waiting for serial evidence")
            ready, _, _ = select.select([proc.stdout], [], [], remaining)
            if ready:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("Unexpected QEMU EOF")
                buf.extend(chunk)

    wait_for(lambda lines: START in lines, 600)
    wait_for(lambda lines: PLAN_EXIT in lines, 600)
    wait_for(monitor_returned, 120)
    wait_for(None, 5)  # Keep watching for contradictory output after the fault.
    if proc.poll() is not None:
        raise ValueError("QEMU exited during observation")


def main():
    cmd = ["qemu-system-aarch64", "-nic", "none", "-machine", "virt,virtualization=on",
           "-cpu", "cortex-a53", "-m", "size=2G", "-display", "none", "-monitor", "none",
           "-serial", "stdio", "-device", f"loader,file={BUILD}/loader.img,addr=0x70000000,cpu-num=0"]
    buf = bytearray()
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        capture(proc, buf)
        validate_serial(buf)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        proc.kill()
        proc.wait()
        LOG.write_bytes(buf)
        print(f"serial log: {LOG}")

    print("Guest reported hardened_malloc loaded and a write-after-free abort")
    print(f"Static glibc missed the same bug: {b'GUEST|WAFS_EXIT=0' in records(buf)}")
    print("Signer reported CRITICAL for the expected Safe hash and refused the injected plan")
    print("VMM blocked the review write, suspended the guest and handled a self-notification")
    return 0


if __name__ == "__main__":
    sys.exit(main())
