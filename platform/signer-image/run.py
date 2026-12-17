#!/usr/bin/env python3
"""Boot the signer-only image under QEMU and drive it over its serial console.

Checks, in order:
  1. the image boots into the signer, with no login and no shell;
  2. it reads a signing request produced by another wallet's implementation;
  3. it decodes the transaction inside and shows what it does;
  4. it refuses a missing BLIND acknowledgement and a wrong signer;
  5. it produces the signature Foundry produces for the same digest;
  6. the build configuration disables networking and modules.

Use --host to run just the console checks against the host release binary.

Development only: under an emulator there is no secure element and no verified
boot, so the phrase used here is Foundry's public test phrase.
"""
import codecs
import hashlib
import os
import pathlib
import re
import select
import subprocess
import sys
import time
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = pathlib.Path.home() / ".cache/osproject/signer-image"
VECTORS = pathlib.Path(__file__).resolve().parent / "vectors"

TEST_PHRASE = "test test test test test test test test test test test junk"
EXPECTED_SIGNER = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
# `cast wallet sign --mnemonic "$TEST_PHRASE" --no-hash <digest>`
EXPECTED_DIGEST = "0x2f128c7140e99f9c0880913191b070a078fdf92e216d1df89ff7f7b65e4a45da"
EXPECTED_ACK = "1:SELECTOR_IS_NOT_BEHAVIOUR"
MISSING_ACK = "REFUSED: finding SELECTOR_IS_NOT_BEHAVIOUR must be explicitly acknowledged before signing"
EXPECTED_SIGNATURE = (
    "6c41afa9f38028749bb734ae6817c158ae298a636cf9ca6344664a196524895c0"
    "095065b752486f9d282f810a4abca5973b944ce29aff5fa164ce8cd115da0bd1b"
)
OTHER_PHRASE = "legal winner thank year wave sausage worth useful legal winner thank yellow"


class Console:
    def __init__(self, proc):
        self.proc, self.buf, self.log = proc, "", []
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def expect(self, needle, timeout=120):
        deadline = time.monotonic() + timeout
        while needle not in self.buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"timed out waiting for {needle!r}\n--- console ---\n{self.buf[-3000:]}")
            ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                raise EOFError(f"signer console closed\n--- console ---\n{self.buf[-3000:]}")
            text = self.decoder.decode(chunk)
            self.buf += text
            self.log.append(text)
        idx = self.buf.index(needle) + len(needle)
        seen, self.buf = self.buf[:idx], self.buf[idx:]
        return seen

    def send(self, line):
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()

    def transcript(self):
        return "".join(self.log)


def boot():
    image, initrd = OUT / "Image", OUT / "initramfs.cpio.gz"
    for p in (image, initrd):
        if not p.exists():
            sys.exit(f"missing {p}. Run platform/signer-image/build.sh first.")
    cmd = [
        "qemu-system-aarch64",
        "-machine", "virt", "-cpu", "cortex-a53", "-m", "512", "-smp", "2",
        "-kernel", str(image), "-initrd", str(initrd),
        "-append", "console=ttyAMA0 panic=-1 quiet",
        "-nic", "none",                      # no network device of any kind
        "-display", "none", "-serial", "stdio", "-monitor", "none",
    ]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def verify_images(folder, pins):
    """Only launch the exact kernel and initramfs recorded in the checkout."""
    expected = {"Image", "initramfs.cpio.gz"}
    for row in pins.read_text(encoding="ascii").splitlines():
        if row.startswith("#") or not row.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})  (Image|initramfs\.cpio\.gz)", row)
        if not match or match[2] not in expected:
            raise ValueError("Unexpected or duplicate entry in signer image pins")
        name = match[2]
        expected.remove(name)
        digest = hashlib.sha256()
        with (folder / name).open("rb") as image:
            for chunk in iter(lambda: image.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != match[1]:
            raise ValueError(f"{name} differs from the recorded image. Rebuild before testing.")
    if expected:
        raise ValueError("Missing signer image pin")


def check_reply(text):
    """Compare one whole response including request ID, signer label and CRC."""
    bodies = re.findall(r"^ur:eth-signature/([a-z]+)\r?$", text, re.MULTILINE)
    if len(bodies) != 1 or text.count("ur:eth-signature/") != 1:
        return False
    # CBOR map from the independent Keystone vector, with the cast signature.
    # 1 = tagged request UUID, 2 = 65-byte signature, 3 = origin "clearsign".
    payload = bytes.fromhex(
        "a301d825509b1deb4d3b7d4bad9bdd2b0d7b3dcb6d025841"
        + EXPECTED_SIGNATURE + "0369636c6561727369676e"
    )
    expected = payload + zlib.crc32(payload).to_bytes(4, "big")
    return len(bodies[0]) == 2 * len(expected) and decode_ur_hex(bodies[0]) == expected.hex()


def check_review(text):
    lines = text.splitlines()

    def single_value(label):
        # Count all rows for the label before checking the displayed value.
        rows = [line for line in lines if line.lstrip().startswith(label)]
        if len(rows) != 1:
            return None
        match = re.fullmatch(re.escape(label) + r" \.+ (.+)", rows[0])
        return match[1] if match else None

    grouped = "0x" + " ".join(EXPECTED_SIGNER[i:i + 4] for i in range(2, len(EXPECTED_SIGNER), 4))
    return {
        "reads the animated request": any(
            line.startswith("Requested by ") and '"metamask"' in line for line in lines
        ),
        "decodes the transaction": (
            any(line.startswith("Action ") and "ERC-20 transfer(address,uint256)" in line
                for line in lines)
            and any(line.startswith("Amount (raw integer units) ") and line.endswith(" 1_000_000")
                    for line in lines)
        ),
        "names the expected signer": single_value("Expected signer") in (EXPECTED_SIGNER, grouped),
        "displays the expected digest": single_value("Transaction signing hash") == EXPECTED_DIGEST,
        "requires the expected blind finding": [
            line.split(" - ", 1)[0] for line in lines if line.startswith(("[BLIND]", "[CRITICAL]"))
        ] == ["[BLIND] " + EXPECTED_ACK],
    }


def exercise(con):
    con.expect("clearsign signer", timeout=180)
    con.expect("ack <N:CODE>")
    results = {"signer console is ready": True}
    con.send("sh")
    con.expect("unknown input: sh")
    results["rejects a shell command"] = True

    for line in (VECTORS / "request-animated.ur").read_text(encoding="ascii").split():
        con.send(line)
    con.expect("-- Signing request")
    results.update(check_review(con.expect("-- Verdict --", timeout=60)))
    if not all(results.values()):
        raise RuntimeError("Unexpected review: " + ", ".join(k for k, ok in results.items() if not ok))

    # Never derive an acknowledgement from console text. This public test
    # vector requires one fixed finding. Verify refusal before any key prompt.
    con.send("sign")
    refused = con.expect("REFUSED: ", timeout=30) + con.expect("\n", timeout=30)
    if ("Enter the recovery phrase" in refused or "ur:eth-signature/" in refused
            or "Signed by " in refused or MISSING_ACK not in refused):
        raise RuntimeError("Expected the missing-acknowledgement refusal before a key prompt")
    results["refuses signing without the blind acknowledgement"] = True
    con.send("ack " + EXPECTED_ACK)
    acknowledged = con.expect("acknowledged " + EXPECTED_ACK, timeout=30)
    if "Enter the recovery phrase" in acknowledged:
        raise RuntimeError("Recovery phrase requested before acknowledgement")

    con.send("sign")
    con.expect("Enter the recovery phrase")
    con.send(OTHER_PHRASE)
    con.send("")
    refused = con.expect("REFUSED: ", timeout=60) + con.expect("\n", timeout=30)
    if ("REFUSED: QR_WRONG_SIGNER:" not in refused or "ur:eth-signature/" in refused
            or "Signed by " in refused):
        raise RuntimeError("Expected the wrong-signer refusal")
    results["refuses the wrong signer"] = True

    con.send("sign")
    con.expect("Enter the recovery phrase")
    con.send(TEST_PHRASE)
    con.send("")
    seen = con.expect("ready for a new request", timeout=90)
    lines = seen.splitlines()
    results["signs with the key the request names"] = [
        s for s in lines if s.startswith("Signed by ")
    ] == ["Signed by " + EXPECTED_SIGNER]
    results["returns the reviewed digest"] = [
        s.split() for s in lines if s.startswith("Digest ")
    ] == [["Digest", EXPECTED_DIGEST]]
    results["one complete reply matches Keystone framing and Foundry signature"] = (
        check_reply(seen) and con.transcript().count("ur:eth-signature/") == 1
    )
    results["shows the reply as a QR code"] = "█" in seen
    return results


def main():
    host = sys.argv[1:] == ["--host"]
    if sys.argv[1:] and not host:
        sys.exit("usage: run.py [--host]")
    if host:
        # Fixed path to the local development binary. No VM or image checks.
        binary = ROOT / "signing-core/target/release/clearsign-device"
        proc = subprocess.Popen(
            [str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        print("Host console test only. No image was booted.")
    else:
        verify_images(OUT, VECTORS.parent / "EXPECTED-HASHES.txt")
        proc = boot()
    con = Console(proc)
    try:
        results = exercise(con)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if not host:
            log = OUT / "serial.log"
            log.write_text(con.transcript())
            print(f"serial log: {log}")

    if not host:
        config = (OUT / "kernel.config").read_text().splitlines()
        results["build configuration disables networking"] = "# CONFIG_NET is not set" in config
        results["build configuration disables modules"] = "# CONFIG_MODULES is not set" in config
    for name, passed in results.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    return 0 if all(results.values()) else 1


def decode_ur_hex(minimal_bytewords: str) -> str:
    """Bytewords-minimal to hex, for checking the signature in the reply."""
    words = (
        "able acid also apex aqua arch atom aunt away axis back bald barn belt beta bias blue body brag brew bulb buzz "
        "calm cash cats chef city claw code cola cook cost crux curl cusp cyan dark data days deli dice diet door down "
        "draw drop drum dull duty each easy echo edge epic even exam exit eyes fact fair fern figs film fish fizz flap "
        "flew flux foxy free frog fuel fund gala game gear gems gift girl glow good gray grim guru gush gyro half hang "
        "hard hawk heat help high hill holy hope horn huts iced idea idle inch inky into iris iron item jade jazz join "
        "jolt jowl judo jugs jump junk jury keep keno kept keys kick kiln king kite kiwi knob lamb lava lazy leaf legs "
        "liar limp lion list logo loud love luau luck lung main many math maze memo menu meow mild mint miss monk nail "
        "navy need news next noon note numb obey oboe omit onyx open oval owls paid part peck play plus poem pool pose "
        "puff puma purr quad quiz race ramp real redo rich road rock roof ruby ruin runs rust safe saga scar sets silk "
        "skew slot soap solo song stub surf swan taco task taxi tent tied time tiny toil tomb toys trip tuna twin ugly "
        "undo unit urge user vast very veto vial vibe view visa void vows wall wand warm wasp wave waxy webs what when "
        "whiz wolf work yank yawn yell yoga yurt zaps zero zest zinc zone zoom"
    ).split()
    table = {w[0] + w[-1]: i for i, w in enumerate(words)}
    pairs = [minimal_bytewords[i:i + 2] for i in range(0, len(minimal_bytewords), 2)]
    try:
        return bytes(table[p] for p in pairs).hex()
    except KeyError:
        return ""


if __name__ == "__main__":
    sys.exit(main())
