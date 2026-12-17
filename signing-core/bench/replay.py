"""Shared definitions for the incident table, generated report and landscape."""

from collections import Counter

ON_PATH = {"SIGNING_DECEPTION_MULTISIG", "SIGNING_DECEPTION_EOA"}
# Highest rank wins *within a label*. This describes output, never prevented loss.
RANK = ("not reviewed", "no finding", "warning", "stop without a named mechanism", "flagged, mechanism named")


def grade(row):
    verdict = row["verdict"]
    if verdict == "DO NOT SIGN":
        if row["specific"] and not row["decisive"]:
            raise ValueError("A named mechanism requires a finding")
        return 4 if row["specific"] else 3
    if verdict == "review warnings":
        return 2
    if verdict == "nothing flagged":
        return 1
    if verdict == "not reviewed" or verdict.startswith("refused: "):
        return 0
    raise ValueError(f"Unrecognized replay verdict {verdict!r}")


def describe(row):
    """Show the recorded reason. A generic stop can include decoded fields."""
    level = grade(row)
    reasons = ", ".join(row["decisive"])
    if level >= 3:
        return "DO NOT SIGN" + (" · " + reasons if reasons else "")
    if level == 2:
        return "Warning" + (" · " + reasons if reasons else "")
    return "Nothing flagged" if level == 1 else "Not reviewed"


def summarize(rows):
    """Count all submitted payloads, including the ones that could not be reviewed."""
    tally = Counter()
    best = {}
    seen = set()
    for row in rows:
        key = (row["chain_id"], row["tx"].lower())
        if key in seen:
            raise ValueError(f"Duplicate payload {key}")
        seen.add(key)
        level = grade(row)
        label = row["incident"]
        tally[RANK[level]] += 1
        if label not in best or level > grade(best[label]):
            best[label] = row
    labels = {}
    for label, row in best.items():
        labels.setdefault(RANK[grade(row)], []).append(label)
    return {k: sorted(names) for k, names in labels.items()}, dict(tally)


def safe_scope(chains):
    chains = list(chains)
    addresses = set()
    pairs = set()
    seen = set()
    sig = fallback = 0
    for c in chains:
        chain = c["chain_id"]
        if chain in seen:
            raise ValueError(f"Duplicate Safe network {chain}")
        seen.add(chain)
        a, b = c["domain_from_signatures"], c["domain_from_service_hash"]
        if min(a, b) < 0 or a + b != c["records"]:
            raise ValueError(f"Unaccounted Safe domain selections on {chain}")
        sig += a
        fallback += b
        for address in c["safes"]:
            addresses.add(address.lower())
            pairs.add((chain, address.lower()))
    return {
        "addresses": len(addresses),
        "pairs": len(pairs),
        "by_signature": sig,
        "fallback": fallback,
        "other_confirmations": sum(c["confirmation_sigs_other_type"] for c in chains),
    }
