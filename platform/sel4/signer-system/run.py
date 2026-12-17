#!/usr/bin/env python3
"""Check the trusted display and the wallet's write fault in the same QEMU run.

The display can report a probe and a failure. Its silence cannot establish that
a store faulted. Require the emulator's separate exception trace as well.
"""
from pathlib import Path
import os
import re
import select
import subprocess
import sys
import tempfile
import time

BUILD = Path(__file__).resolve().parent / "build"
PROBE = b"DISPLAY|trusted signer started the forbidden-write probe"
EXPECTED_HASH = b"0xa62b640da6d5c542052b0aa17fd0a8a549d0a02b48e2e5a0ec06aba49b47df2d"
# wallet_ui.c writes review[1]. signer.system maps review at 0x4100000.
PROBE_ADDRESS = 0x4100001


def displayed(buf):
    lines = buf.replace(b"\r\n", b"\n").split(b"\n")
    if lines[-1] or lines.count(PROBE) != 1 or b"DISPLAY|ISOLATION FAILURE" in buf:
        return False
    review = lines[:lines.index(PROBE)]
    hashes = [line for line in review if line.startswith(b"DISPLAY|REVIEW|Safe transaction hash ")]
    return (review[-1:] == [b"DISPLAY|highest severity: CRITICAL"]
            and len(hashes) == 1 and hashes[0].endswith(b" " + EXPECTED_HASH))


def fault_pc(trace):
    """Recognize one complete AArch64 write permission fault at the review byte."""
    faults = [part for part in trace.split("Taking exception ") if "[Data Abort]" in part]
    if len(faults) != 1:
        return None
    fault = faults[0]
    if not fault.startswith("4 [Data Abort] on CPU 0\n...from EL0 to EL2\n"):
        return None

    def field(name):
        values = re.findall(r"^\.\.\.with " + name + r" (0x[\da-fA-F]+)$", fault, re.MULTILINE)
        return int(values[0], 16) if len(values) == 1 else None

    # QEMU prints both the exception class and the syndrome on one line.
    words = re.findall(r"^\.\.\.with ESR 0x24/(0x[\da-fA-F]+)$", fault, re.MULTILINE)
    if len(words) != 1:
        return None
    esr = int(words[0], 16)
    # EC 0x24 = lower-EL data abort. WnR bit 6 must be set. Reject a
    # translation-table walk (S1PTW), invalid FAR or a non-permission fault.
    if (esr >> 26 != 0x24 or not (esr & (1 << 6)) or esr & ((1 << 7) | (1 << 10))
            or (esr & 0x3f) not in (0x0d, 0x0e, 0x0f)
            or field("FAR") != PROBE_ADDRESS):
        return None
    return field("ELR")


def wallet_store(pc):
    """Tie the trapped PC to the store in this build, without pinning a PC."""
    args = ["aarch64-elf-objdump", "-d", f"--start-address={pc}", f"--stop-address={pc + 4}"]
    found = []
    for name in ("wallet_ui", "display", "signer"):
        dump = subprocess.check_output([*args, BUILD / (name + ".elf")], text=True, timeout=10)
        store = re.search(rf"^\s*{pc:x}:\s+[0-9a-f]+\s+strb\s+wzr,\s*\[x\d+,\s*#1\]", dump, re.M)
        if store:
            found.append(name)
            if not re.search(r"<notified(?:\+0x[0-9a-f]+)?>:", dump):
                return False
    return found == ["wallet_ui"]


def observe(proc, timeout):
    buf = bytearray()
    end = time.monotonic() + timeout
    announced = False
    while time.monotonic() < end:
        ready, _, _ = select.select([proc.stdout], [], [], 0.2)
        if not ready:
            continue
        chunk = os.read(proc.stdout.fileno(), 65536)
        if not chunk:
            return bytes(buf), False
        buf.extend(chunk)
        if b"DISPLAY|ISOLATION FAILURE" in buf or len(buf) > 1024 * 1024:
            return bytes(buf), False
        if not announced and PROBE + b"\n" in buf.replace(b"\r\n", b"\n"):
            announced = True
            end = time.monotonic() + 5
    return bytes(buf), announced and proc.poll() is None


def main():
    timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 120
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        log = Path(tmp) / "exceptions.log"
        cmd = [
            "qemu-system-aarch64", "-nic", "none", "-machine", "virt,virtualization=on",
            "-cpu", "cortex-a53", "-m", "size=2G", "-display", "none", "-monitor", "none",
            "-serial", "stdio", "-d", "int", "-D", str(log),
            "-device", f"loader,file={BUILD / 'loader.img'},addr=0x70000000,cpu-num=0",
        ]
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
            try:
                buf, observed = observe(proc, timeout)
            finally:
                proc.kill()
                proc.wait()
        (BUILD / "serial.log").write_bytes(buf)
        pc = fault_pc(log.read_text(encoding="ascii", errors="replace"))
        log.replace(BUILD / "exceptions.log")
    report = displayed(buf)
    blocked = pc is not None and wallet_store(pc)
    print(f"trusted display reported CRITICAL with the expected Safe hash: {report}")
    print(f"probe announced, five seconds without failure notification: {observed}")
    print(f"QEMU reported a permission fault at the wallet review store: {blocked}")
    if blocked:
        print(f"review byte {PROBE_ADDRESS:#x}, wallet PC {pc:#x}")
    return 0 if report and observed and blocked else 1


if __name__ == "__main__":
    sys.exit(main())
