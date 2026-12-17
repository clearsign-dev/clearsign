#!/usr/bin/env python3
"""
Boot the verified Alpine ARM64 image under QEMU with NO network device, hand it
the statically linked clearsign binary on a read-only virtual FAT drive, run the
decoder against the synthetic Safe vector, check its review, and power off.
This driver only reviews. Signing is covered by the host integration tests.

Development only. The host controls the guest's memory, keyboard and display.
Use only public fixtures. This guest has a root shell.

Usage: python3 vm/dev_signer_demo.py [--timeout SECONDS]
"""
import argparse
import hashlib
import os
import pathlib
import select
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PINS = dict(
    line.split("=", 1) for line in (ROOT / "config/pins.env").read_text().splitlines()
    if "=" in line and not line.lstrip().startswith("#")
)
ISO = ROOT / f"vm/images/alpine-virt-{PINS['ALPINE_VERSION']}-aarch64.iso"
BINARY = ROOT / "signing-core/target/aarch64-unknown-linux-musl/release/clearsign"
FIRMWARE = pathlib.Path("/opt/homebrew/share/qemu/edk2-aarch64-code.fd")

# Bybit-pattern Safe transaction (synthetic target), same as test vector B.
DEMO = (
    "/mnt/cs/clearsign safe-tx --chain-id 1 "
    "--safe 0x1Db92e2EeBC8E0c075a02BeA49a2935BcD2dFCF4 "
    "--to 0x00000000000000000000000000000000DeaDBeef --nonce 71 --operation 1 --safe-tx-gas 45746 "
    "--data 0xa9059cbb000000000000000000000000000000000000000000000000000000000000dead"
    "0000000000000000000000000000000000000000000000000000000000000000"
)


# SHA-256 of the complete public review on stdout, including the final LF.
# This pins the display, separately from the Safe hash in test_dev_signer_demo.py.
REVIEW_SHA256 = "a7fbd62c1a6ff9803759b3d930dc099e8d9a39ec4ed84ae304efaa9e36f26b30"


class Console:
    def __init__(self, proc, log):
        self.proc, self.log, self.buf = proc, log, ""

    def expect(self, needle, deadline):
        while needle not in self.buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"timed out waiting for {needle!r}")
            ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(self.proc.stdout.fileno(), 4096)
            if not chunk:
                raise EOFError("QEMU exited")
            text = chunk.decode("utf-8", "replace")
            self.buf += text
            self.log.write(text)
            self.log.flush()
        idx = self.buf.index(needle) + len(needle)
        consumed, self.buf = self.buf[:idx], self.buf[idx:]
        return consumed

    def send(self, line):
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()


def guest(con, deadline, tag, command, status=0):
    # Assemble markers in the shell so a terminal echo cannot supply them.
    # Capture the command's own status before running anything else.
    con.send(f"printf '\\nCS_%s_BEGIN\\n' {tag}; {command}; "
             f"printf 'CS_%s_EXIT=%s\\n' {tag} \"$?\"")
    reply = con.expect("# ", deadline).replace("\r\n", "\n")
    lines = reply.split("\n")  # the last line is the shell prompt
    begin, end = f"CS_{tag}_BEGIN", f"CS_{tag}_EXIT={status}"
    if [s for s in lines if s.startswith("CS_")] != [begin, end] or lines[-2] != end:
        raise RuntimeError(f"Missing or unexpected {tag} response")
    return "".join(s + "\n" for s in lines[lines.index(begin) + 1:-2])


def exercise(con, deadline):
    con.expect("login:", deadline)
    con.send("root")
    con.expect("# ", deadline)
    # Alpine aliases ls to colorize the console, so expand the device paths directly.
    if guest(con, deadline, "NET", "printf '%s\\n' /sys/class/net/*") != "/sys/class/net/lo\n":
        raise RuntimeError("Expected only the loopback interface")
    if guest(con, deadline, "ARCH", "uname -m") != "aarch64\n":
        raise RuntimeError("Expected an ARM64 guest")
    guest(con, deadline, "MOUNT", "mkdir -p /mnt/cs && "
          "(mount -t vfat -o ro /dev/vdb1 /mnt/cs 2>/dev/null || "
          "mount -t vfat -o ro /dev/vdb /mnt/cs)")
    review = guest(con, deadline, "REVIEW", DEMO, status=3)
    if hashlib.sha256(review.encode()).hexdigest() != REVIEW_SHA256:
        raise RuntimeError("Unexpected public Safe review")
    con.send("poweroff")
    if con.proc.wait(timeout=max(0, deadline - time.monotonic())) != 0:
        raise RuntimeError("QEMU did not exit cleanly")


def check_iso(image, expected):
    """Check the same digest at boot, including when the download was skipped."""
    digest = hashlib.sha256()
    with image.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError("Wrong Alpine image digest. Run vm/fetch-alpine.sh.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()

    for p in (ISO, BINARY, FIRMWARE):
        if not p.is_file():
            sys.exit(f"missing {p.name}. See vm/README.md for prerequisites.")

    check_iso(ISO, PINS["ALPINE_ISO_SHA256"])
    with tempfile.TemporaryDirectory(prefix="clearsign-share-") as folder:
        boot(pathlib.Path(folder), args.timeout)
    print("PASS Alpine public Safe review only. See vm/run/serial.log.")


def boot(share, timeout):
    shutil.copy2(BINARY, share / "clearsign")
    run_dir = ROOT / "vm/run"
    run_dir.mkdir(exist_ok=True)
    log_path = run_dir / "serial.log"

    cmd = [
        "qemu-system-aarch64",
        "-machine", "virt", "-accel", "hvf", "-cpu", "host",
        "-m", "1024", "-smp", "2",
        "-bios", str(FIRMWARE),
        "-drive", f"if=virtio,format=raw,readonly=on,file={ISO}",
        "-drive", f"if=virtio,format=raw,readonly=on,file=fat:ro:{share}",
        "-nic", "none",                       # no network device at all
        "-display", "none", "-serial", "stdio", "-monitor", "none",
    ]
    deadline = time.monotonic() + timeout
    with open(log_path, "w") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        con = Console(proc, log)
        try:
            exercise(con, deadline)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    main()
