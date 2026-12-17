"""Check 16 KiB ELF and ZIP alignment in the assembled ClearSign Android APK."""

import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib

# https://developer.android.com/guide/practices/page-sizes
PAGE = 16 * 1024
MACHINES = {"arm64-v8a": 183, "x86_64": 62}
REQUIRED = ("libclearsign_native.so", "libexpo-modules-core.so", "libexpo-modules-jsi.so")
ELF64 = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")
PT_LOAD, PT_GNU_RELRO, PF_W = 1, 0x6474E552, 2


def check_elf(data, abi):
    if len(data) < ELF64.size:
        raise ValueError("truncated ELF header")
    ident, kind, machine, version, _, off, _, _, size, stride, count, *_ = ELF64.unpack_from(data)
    if (ident[:7] != b"\x7fELF\x02\x01\x01" or kind != 3 or version != 1
            or machine != MACHINES[abi] or size != ELF64.size):
        raise ValueError(f"expected a little-endian ELF64 shared object for {abi}")
    if (stride != PHDR.size or off < size or count in (0, 0xFFFF)
            or off + count * stride > len(data)):
        raise ValueError("invalid ELF program header table")

    loads = []
    relro_ends = []
    for i in range(count):
        tag, flags, offset, addr, _, filesz, memsz, align = PHDR.unpack_from(data, off + i * stride)
        if tag == PT_GNU_RELRO and memsz:
            relro_ends.append(addr + memsz)
        if tag != PT_LOAD:
            continue
        if filesz > memsz or offset + filesz > len(data):
            raise ValueError(f"invalid PT_LOAD[{i}] file range")
        if align < PAGE or align & (align - 1):
            raise ValueError(f"PT_LOAD[{i}] p_align={align}, need a power of two >= {PAGE}")
        # The two addresses can be unaligned individually but must agree modulo p_align.
        if (addr - offset) % align:
            raise ValueError(f"PT_LOAD[{i}] virtual address and file offset disagree modulo {align}")
        if memsz:
            loads.append((addr, addr + memsz, flags))

    if not loads:
        raise ValueError("no nonempty PT_LOAD segment")
    for end in relro_ends:
        if end % PAGE and any(start < end < stop and flags & PF_W for start, stop, flags in loads):
            raise ValueError(f"GNU_RELRO ends at {end:#x} before writable data on the same page")


def check_libraries(apk):
    required = {f"lib/{abi}/{name}" for abi in MACHINES for name in REQUIRED}
    seen = set()
    with zipfile.ZipFile(apk) as archive:
        manifests = [e for e in archive.infolist() if e.filename == "AndroidManifest.xml"]
        if len(manifests) != 1 or not manifests[0].file_size:
            raise ValueError("expected one nonempty AndroidManifest.xml")
        for entry in archive.infolist():
            name = entry.filename
            if not name.startswith("lib/") or not name.endswith(".so"):
                continue
            abi = name.split("/")[1]
            if abi not in MACHINES:
                continue
            if name in seen:
                raise ValueError(f"duplicate library {name}")
            seen.add(name)
            try:
                check_elf(archive.read(entry), abi)
            except ValueError as error:
                raise ValueError(f"{name} — {error}") from error
    if required - seen:
        raise ValueError("missing required libraries " + ", ".join(sorted(required - seen)))
    return len(seen)


def find_zipalign():
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if not os.environ.get(key):
            continue
        tools = {}
        for tool in (Path(os.environ[key]) / "build-tools").glob("*/zipalign"):
            version = tool.parent.name.split(".")
            if len(version) != 3 or not all(v.isdecimal() for v in version):
                continue
            if tool.is_file() and os.access(tool, os.X_OK):
                tools[tuple(map(int, version))] = tool
        if tools and max(tools) >= (35, 0, 0):
            return tools[max(tools)]
    tool = shutil.which("zipalign")
    if not tool:
        raise FileNotFoundError("zipalign missing, install Android SDK Build Tools 35+ or set PATH")
    return tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    apk = parser.parse_args().apk.resolve()
    try:
        count = check_libraries(apk)
        # Check only. There is no output APK, repacking or signing step.
        subprocess.run([find_zipalign(), "-c", "-P", "16", "-v", "4", apk], check=True, timeout=120)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error,
            subprocess.SubprocessError) as error:
        sys.exit(f"16 KiB alignment check failed for {apk} — {error}")
    print(f"16 KiB alignment passed for {count} arm64-v8a and x86_64 libraries and APK {apk}")


if __name__ == "__main__":
    main()
