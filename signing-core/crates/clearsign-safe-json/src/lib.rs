//! Reading a Safe transaction the way a signer actually has one.
//!
//! Nobody preparing a transaction has its fields as command-line flags. They
//! have it in Safe{Wallet}, or as JSON from Safe's Transaction Service. Asking
//! them to retype it by hand is both a barrier and a hazard — a mistyped nonce
//! produces a different hash and a confusing failure, and a *correctly* typed
//! field copied from a compromised screen produces a confident review of the
//! wrong thing.
//!
//! So this reads the JSON directly. Two rules make that safe:
//!
//! 1. Only the fields that are actually signed are read. Everything else the
//!    service returns — including `dataDecoded`, its own opinion of what the
//!    calldata means — is ignored. That opinion comes from the same
//!    infrastructure the signer is trying to check.
//! 2. The `safeTxHash` in the file is never believed. It is recomputed from the
//!    fields, and a disagreement is reported loudly, because the only reason
//!    the two would differ is that something in between is not telling the truth.

use clearsign::{DomainVersion, Review, SafeTransaction, Severity, U256, hex};

mod strict_json;
pub mod typed_data;

/// The largest record this will look at, checked before anything is parsed.
///
/// A Safe transaction record is a few kilobytes; a very large batch is tens.
/// The cap is far above anything real and far below anything that could exhaust
/// memory — and it is applied to the *text*, before `serde_json` builds a value
/// out of it, because a limit enforced after the allocation it is meant to
/// prevent is not a limit.
pub const MAX_RECORD_BYTES: usize = 1024 * 1024;
use serde_json::Value;

pub struct FromJson {
    pub tx: SafeTransaction,
    /// The hash the file claims, if it carried one.
    pub claimed_hash: Option<[u8; 32]>,
    /// Where the chain ID came from, for the person reading the output.
    pub chain_id_source: &'static str,
    /// Refund fields the file gave as `null` and that were read as the zero
    /// address. Safe's service writes `null` this way for some executed
    /// transactions. The reading is never left as an assumption: a file that
    /// does this must carry a `safeTxHash`, every caller recomputes the hash
    /// from the fields and refuses on any disagreement, and so the zero address
    /// is only ever used when the hash proves it is what was signed.
    pub null_read_as_zero: Vec<&'static str>,
}

/// Parse a Safe Transaction Service record, or the equivalent copied out of
/// Safe{Wallet}.
///
/// `chain_id_flag` is used when the JSON does not carry one. The chain ID is
/// part of what gets signed, so it is never guessed: with neither, this fails.
pub fn parse(json: &str, chain_id_flag: Option<u64>) -> Result<FromJson, String> {
    if json.len() > MAX_RECORD_BYTES {
        return Err(format!(
            "this record is {} bytes; the limit is {MAX_RECORD_BYTES}. A Safe transaction is a few \
             kilobytes, so something is wrong with the file rather than with the limit.",
            json.len()
        ));
    }
    let strict_json::UniqueValue(v) =
        serde_json::from_str(json).map_err(|e| format!("not valid JSON: {e}"))?;
    // A Transaction Service listing wraps the records in "results".
    let v = match v.get("results").and_then(Value::as_array) {
        Some(results) if results.len() == 1 => results.first().unwrap_or(&Value::Null).clone(),
        Some(results) => {
            return Err(format!(
                "this file holds {} transactions; save the one you are signing on its own",
                results.len()
            ));
        }
        None => v,
    };

    let (chain_id, chain_id_source) = match (uint(&v, "chainId")?, chain_id_flag) {
        (Some(from_file), Some(from_flag)) if from_file != from_flag => {
            return Err(format!(
                "the file says chain {from_file} and --chain-id says {from_flag}. \
                 The chain ID is part of what you sign, so this will not be guessed"
            ));
        }
        (Some(from_file), _) => (from_file, "the file"),
        (None, Some(from_flag)) => (from_flag, "--chain-id"),
        (None, None) => {
            return Err(String::from(
                "the file does not say which chain this is, and the chain ID is part of what you \
                 sign. Pass --chain-id (1 for Ethereum mainnet, 137 for Polygon, and so on)",
            ));
        }
    };

    let mut null_read_as_zero = Vec::new();
    let tx = SafeTransaction {
        chain_id: U256::from_u64(chain_id),
        safe: address(&v, "safe")?,
        to: address(&v, "to")?,
        value: u256(&v, "value")?,
        data: match v.get("data") {
            None | Some(Value::Null) => Vec::new(),
            Some(Value::String(s)) if s.is_empty() => Vec::new(),
            Some(Value::String(s)) => {
                hex::decode(s).map_err(|e| format!("data is not hexadecimal: {e}"))?
            }
            Some(_) => return Err(String::from("data should be a hex string or null")),
        },
        operation: u8::try_from(
            uint(&v, "operation")?.ok_or_else(|| "the file has no operation".to_owned())?,
        )
        .map_err(|_| "operation should be 0 (call) or 1 (delegatecall)".to_owned())?,
        safe_tx_gas: u256(&v, "safeTxGas")?,
        base_gas: u256(&v, "baseGas")?,
        gas_price: u256(&v, "gasPrice")?,
        gas_token: refund_address(&v, "gasToken", &mut null_read_as_zero)?,
        refund_receiver: refund_address(&v, "refundReceiver", &mut null_read_as_zero)?,
        nonce: u256(&v, "nonce")?,
    };

    let claimed_hash = match v.get("safeTxHash") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => {
            let bytes =
                hex::decode(s).map_err(|e| format!("safeTxHash is not hexadecimal: {e}"))?;
            Some(
                <[u8; 32]>::try_from(bytes.as_slice())
                    .map_err(|_| "safeTxHash is not 32 bytes".to_owned())?,
            )
        }
        Some(_) => return Err(String::from("safeTxHash should be a hex string")),
    };

    if !null_read_as_zero.is_empty() && claimed_hash.is_none() {
        return Err(format!(
            "the file gives {} as null and carries no safeTxHash, so there is nothing to show \
             what was signed in their place. Copy the record again with its safeTxHash",
            null_read_as_zero.join(" and ")
        ));
    }

    Ok(FromJson {
        tx,
        claimed_hash,
        chain_id_source,
        null_read_as_zero,
    })
}

/// A field that may arrive as a JSON number or as a decimal string. The
/// Transaction Service uses both, sometimes for the same field on different
/// endpoints, so neither form is treated as the odd one out.
fn uint(v: &Value, key: &str) -> Result<Option<u64>, String> {
    match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) => n
            .as_u64()
            .ok_or_else(|| format!("{key} is not a whole, non-negative number"))
            .map(Some),
        Some(Value::String(s)) => s
            .parse::<u64>()
            .map_err(|_| format!("{key} is {s:?}, which is not a whole number"))
            .map(Some),
        Some(_) => Err(format!("{key} should be a number")),
    }
}

fn u256(v: &Value, key: &str) -> Result<U256, String> {
    match v.get(key) {
        None | Some(Value::Null) => Err(format!("the file has no {key}")),
        Some(Value::Number(n)) => n
            .as_u64()
            .map(U256::from_u64)
            .ok_or_else(|| format!("{key} is not a whole, non-negative number")),
        // Values here can exceed u64 — a wei amount easily does — so decimal
        // strings are parsed at full width rather than through u64.
        Some(Value::String(s)) => {
            U256::from_decimal(s).map_err(|e| format!("{key} is {s:?}, which is not a number: {e}"))
        }
        Some(_) => Err(format!("{key} should be a number or a decimal string")),
    }
}

/// `gasToken` and `refundReceiver`: an address, or `null`, which is read as the
/// zero address and recorded so that the hash check can confirm it.
fn refund_address(
    v: &Value,
    key: &'static str,
    nulls: &mut Vec<&'static str>,
) -> Result<[u8; 20], String> {
    if let Some(Value::Null) = v.get(key) {
        nulls.push(key);
        return Ok([0u8; 20]);
    }
    address(v, key)
}

fn address(v: &Value, key: &str) -> Result<[u8; 20], String> {
    let s = match v.get(key) {
        Some(Value::String(s)) => s,
        None | Some(Value::Null) => return Err(format!("the file has no {key}")),
        Some(_) => return Err(format!("{key} should be an address")),
    };
    let bytes = hex::decode(s).map_err(|e| format!("{key} is not hexadecimal: {e}"))?;
    <[u8; 20]>::try_from(bytes.as_slice()).map_err(|_| format!("{key} is not a 20-byte address"))
}

/// Say in the review itself, where every screen that shows the review shows
/// it, that the file gave these fields as null and they were read as the zero
/// address. [`parse`] accepts that only from a file that carries a hash, and
/// the hash is checked against the fields before anything is reviewed.
pub fn note_null_fields(review: &mut Review, null_read_as_zero: &[&str]) {
    if null_read_as_zero.is_empty() {
        return;
    }
    review.find(
        Severity::Info,
        "NULL_READ_AS_ZERO",
        format!(
            "The file gives {} as null. They were read as the zero address, and the file's own \
             safeTxHash confirms that reading.",
            null_read_as_zero.join(" and ")
        ),
    );
}

/// A transaction read from JSON, reviewed, with the question of which Safe
/// domain it belongs to already settled.
pub struct Reviewed {
    pub review: Review,
    pub tx: SafeTransaction,
    pub hash: [u8; 32],
    pub version: DomainVersion,
    /// How the version was decided, in words fit for a screen.
    pub version_source: &'static str,
    pub chain_id_source: &'static str,
    /// True when the file carried a hash and it matched the one computed here.
    pub hash_confirmed: bool,
}

/// Read, settle the domain, and review — the whole flow, in one place.
///
/// Which domain a Safe uses changes the hash, and therefore changes what is
/// signed. Older Safes (v1.1.x and v1.2.0) leave the chain ID out of it; v1.3.0 and later
/// put it in. Getting this wrong produces a confident review of a hash nobody
/// will ever see, so it is never guessed: either the caller says, or the hash in
/// the file settles it, or this refuses.
///
/// Bybit's Safe was on the older domain. A tool that assumed the newer one would
/// have shown its signers a hash matching nothing.
pub fn review_json(
    json: &str,
    chain_id_flag: Option<u64>,
    version_flag: Option<DomainVersion>,
) -> Result<Reviewed, String> {
    let parsed = parse(json, chain_id_flag)?;

    let (version, version_source) = match (version_flag, parsed.claimed_hash) {
        (Some(v), _) => (v, "you said so"),
        (None, Some(claimed)) => {
            let modern = clearsign::safe_transaction_hash(&parsed.tx, DomainVersion::V1_3Plus);
            let legacy = clearsign::safe_transaction_hash(&parsed.tx, DomainVersion::Legacy);
            if claimed == modern {
                (
                    DomainVersion::V1_3Plus,
                    "the hash in the file matches this domain",
                )
            } else if claimed == legacy {
                (
                    DomainVersion::Legacy,
                    "the hash in the file matches this domain",
                )
            } else {
                return Err(format!(
                    "the hash in this file is not the hash of the fields in it, under either Safe \
                     domain. Do not sign anything from this file: either it was altered after it \
                     was prepared, or whatever produced it is not telling you the truth about what \
                     it contains.\n\n  the file says          {}\n  v1.3.0 or later        {}\n  \
                     v1.1.x or v1.2.0       {}",
                    hex::encode_prefixed(&claimed),
                    hex::encode_prefixed(&modern),
                    hex::encode_prefixed(&legacy),
                ));
            }
        }
        (None, None) => {
            return Err(String::from(
                "this file carries no safeTxHash, so there is nothing to tell which Safe contract \
                 version it is for — and that changes the hash you would be signing. Say which it \
                 is: 1.1.x, 1.2.0 or 1.3.0+ (your Safe's version is in Safe{Wallet} under Settings)",
            ));
        }
    };

    let hash = clearsign::safe_transaction_hash(&parsed.tx, version);
    if let Some(claimed) = parsed.claimed_hash {
        if claimed != hash {
            return Err(String::from(
                "the hash in this file does not match the fields in it under the version given. \
                 Check the version, and do not sign until they agree",
            ));
        }
    }

    let mut review = clearsign::review_safe_transaction(&parsed.tx, version);
    note_null_fields(&mut review, &parsed.null_read_as_zero);
    Ok(Reviewed {
        review,
        tx: parsed.tx,
        hash,
        version,
        version_source,
        chain_id_source: parsed.chain_id_source,
        hash_confirmed: parsed.claimed_hash.is_some(),
    })
}
