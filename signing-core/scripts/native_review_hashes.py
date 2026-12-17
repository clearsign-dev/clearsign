"""Hash the complete replies returned by the compiled native review interface.

Used by check-review-hosts.mjs. Each input line is one UTF-8 Safe record.
Do not parse and re-encode these records before handing them to either engine.
"""
import ctypes as c
import hashlib
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parent.parent
    name = {"darwin": "libclearsign_native.dylib", "win32": "clearsign_native.dll"}.get(
        sys.platform, "libclearsign_native.so"
    )
    engine = c.CDLL(str(root / "target/release" / name))
    review = engine.clearsign_review_safe_json
    review.argtypes = [
        c.c_char_p, c.c_size_t, c.c_uint64, c.c_uint32, c.c_void_p, c.c_size_t
    ]
    review.restype = c.c_ssize_t
    chain, version = map(int, sys.argv[1:])
    if not (0 <= chain < 2**64 and 0 <= version < 2**32):
        raise ValueError("Option outside the ABI range")
    for line in sys.stdin.buffer:
        record = line.removesuffix(b"\n")
        args = (record, len(record), chain, version)
        size = review(*args, None, 0)
        if not 0 < size <= 4 * 1024 * 1024:
            raise ValueError(f"Unexpected native response size {size}")
        buffer = c.create_string_buffer(size)
        if review(*args, buffer, size) != size:
            raise ValueError("Inconsistent native response length")
        print(hashlib.sha256(buffer.raw).hexdigest())


if __name__ == "__main__":
    main()
