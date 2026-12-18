"""Exercise the real C ABI. Only the bundled public fixtures are read."""
import ctypes as c
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "assets/fixtures"
LIBRARY = "libclearsign_native." + ("dylib" if sys.platform == "darwin" else "so")
engine = c.CDLL(str(HERE.parents[1] / "signing-core/target/release" / LIBRARY))
payments = engine.clearsign_check_payments_json
review = engine.clearsign_review_safe_json
for call, middle in ((payments, [c.c_char_p, c.c_size_t]), (review, [c.c_uint64, c.c_uint32])):
    call.restype = c.c_ssize_t
    call.argtypes = [c.c_char_p, c.c_size_t, *middle, c.c_void_p, c.c_size_t]


def request(function, *args):
    required = function(*args, None, 0)
    if required <= 0 or required > 2**20:
        raise ValueError(f"Unexpected size {required}")
    buffer = c.create_string_buffer(required)
    if function(*args, buffer, required) != required:
        raise ValueError("Inconsistent output length")
    return json.loads(buffer.raw.decode("utf-8"))


original = (FIXTURES / "payments.json").read_bytes()
record = (FIXTURES / "safe-250.json").read_bytes()
incident = (FIXTURES / "bybit-safe-tx.json").read_bytes()
recipient = json.loads(original)["payments"][0]["recipient"].encode("ascii")
changed = original.replace(recipient, recipient[:-1] + b"7", 1)

# Only the synthetic copy changes. Keep the old hash once as a refusal case.
copied = json.loads(record)
address = recipient[2:].decode("ascii")
copied["data"] = copied["data"].replace(address, address[:-1] + "7", 1)
stale_hash = json.dumps(copied, indent=2).encode("utf-8")
del copied["safeTxHash"]
changed_proposal = json.dumps(copied, indent=2).encode("utf-8")


def check(plan, proposal=record):
    return request(payments, plan, len(plan), proposal, len(proposal))


print(json.dumps({
    "proposal": check(original, changed_proposal),
    "list": check(original),
    "changed": check(changed),
    "staleHash": check(original, stale_hash),
    "duplicate": check(original.replace(b'"chainId": 1', b'"chainId": 1,"chainId": 1', 1)),
    "incident": request(review, incident, len(incident), 1, 0),
    "unknownVersion": request(review, record, len(record), 1, 2),
    "refused": request(review, incident, len(incident), 1, 3),
}))
