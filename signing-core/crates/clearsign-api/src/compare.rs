use crate::{API_VERSION, ReviewResponse, domain_name, review_record, review_response};
use clearsign::{address::checksummed, hex::encode_prefixed, keccak::keccak256};
use clearsign_safe_json::Reviewed;
use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct FieldChange {
    pub field: String,
    pub before: String,
    pub after: String,
}

/// An empty change list means equal transactions. A refusal has no list or reviews.
#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CompareResponse {
    pub api_version: u32,
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub changes: Option<Vec<FieldChange>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reference: Option<ReviewResponse>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub candidate: Option<ReviewResponse>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
}

impl CompareResponse {
    pub fn refusal(message: impl Into<String>) -> Self {
        Self {
            api_version: API_VERSION,
            ok: false,
            changes: None,
            reference: None,
            candidate: None,
            message: Some(message.into()),
        }
    }
}

/// Compare two independently reviewed records, using the same chain and domain
/// options as [`crate::review_safe_json`]. Equality says nothing about safety.
pub fn compare_safe_json(
    reference: &str,
    candidate: &str,
    chain_id: u64,
    version: u32,
) -> CompareResponse {
    if !matches!(version, 0 | 1 | 3) {
        return CompareResponse::refusal("Safe domain version must be 0, 1 or 3");
    }
    let left = match checked_record(reference, chain_id, version) {
        Ok(record) => record,
        Err(message) => return CompareResponse::refusal(format!("reference: {message}")),
    };
    let right = match checked_record(candidate, chain_id, version) {
        Ok(record) => record,
        Err(message) => return CompareResponse::refusal(format!("candidate: {message}")),
    };
    CompareResponse {
        api_version: API_VERSION,
        ok: true,
        changes: Some(changes(&left, &right)),
        reference: Some(review_response(left)),
        candidate: Some(review_response(right)),
        message: None,
    }
}

pub fn compare_safe_json_string(
    reference: &str,
    candidate: &str,
    chain_id: u64,
    version: u32,
) -> Result<String, serde_json::Error> {
    serde_json::to_string(&compare_safe_json(reference, candidate, chain_id, version))
}

/// Review one unambiguous service record. The caller validates the domain
/// option (0, 1 or 3) before checking individual records.
pub(super) fn checked_record(text: &str, chain_id: u64, version: u32) -> Result<Reviewed, String> {
    // Always give the original bytes to the bounded, duplicate-rejecting reader.
    let reviewed = review_record(text, chain_id, version)?;
    if reviewed.tx.operation > 1 || reviewed.review.has("SAFE_INVALID_OPERATION") {
        return Err("operation must be 0 (CALL) or 1 (DELEGATECALL)".into());
    }
    if reviewed.tx.chain_id.is_zero() {
        return Err("a nonzero chain ID is required".into());
    }

    // The service reader unwraps a single result and ignores sibling fields.
    // A comparison must never silently choose between two possible records.
    let root: Value = serde_json::from_str(text).map_err(|error| error.to_string())?;
    let record = if let Some(results) = root.get("results") {
        let Some([record]) = results.as_array().map(Vec::as_slice) else {
            return Err("results must contain exactly one Safe record".into());
        };
        if root.as_object().is_some_and(|obj| {
            obj.keys().any(|key| {
                !matches!(
                    key.as_str(),
                    "results" | "count" | "next" | "previous" | "countUniqueNonce"
                )
            })
        }) || record.get("results").is_some()
        {
            return Err("ambiguous Safe results wrapper".into());
        }
        record
    } else {
        &root
    };
    if record.get("domain").is_some() {
        return Err("use a Safe service record without a separate domain object".into());
    }
    Ok(reviewed)
}

fn calldata(data: &[u8]) -> String {
    if data.len() <= 96 {
        return encode_prefixed(data);
    }
    format!(
        "{} bytes, keccak256 {}",
        data.len(),
        encode_prefixed(&keccak256(data))
    )
}

fn changes(left: &Reviewed, right: &Reviewed) -> Vec<FieldChange> {
    let mut changes = Vec::new();
    let mut add = |field: &str, before: String, after: String| {
        if before != after {
            changes.push(FieldChange {
                field: field.to_owned(),
                before,
                after,
            });
        }
    };
    let (a, b) = (&left.tx, &right.tx);
    let operation = |op| String::from(if op == 0 { "CALL" } else { "DELEGATECALL" });
    add("safe", checksummed(&a.safe), checksummed(&b.safe));
    add("chainId", a.chain_id.to_decimal(), b.chain_id.to_decimal());
    add(
        "domain",
        domain_name(left.version).into(),
        domain_name(right.version).into(),
    );
    add("to", checksummed(&a.to), checksummed(&b.to));
    add("value", a.value.to_decimal(), b.value.to_decimal());
    add("operation", operation(a.operation), operation(b.operation));
    if a.data != b.data {
        add("data", calldata(&a.data), calldata(&b.data));
    }
    add(
        "safeTxGas",
        a.safe_tx_gas.to_decimal(),
        b.safe_tx_gas.to_decimal(),
    );
    add("baseGas", a.base_gas.to_decimal(), b.base_gas.to_decimal());
    add(
        "gasPrice",
        a.gas_price.to_decimal(),
        b.gas_price.to_decimal(),
    );
    add(
        "gasToken",
        checksummed(&a.gas_token),
        checksummed(&b.gas_token),
    );
    add(
        "refundReceiver",
        checksummed(&a.refund_receiver),
        checksummed(&b.refund_receiver),
    );
    add("nonce", a.nonce.to_decimal(), b.nonce.to_decimal());

    // Only annotate matching calls the reviewer decoded on both sides. Never
    // interpret service-supplied dataDecoded or guess at opaque delegatecalls.
    if a.data != b.data {
        for (before, after) in left.review.sections.iter().zip(&right.review.sections) {
            if before.title != after.title {
                continue;
            }
            for (label, old) in &before.fields {
                let name = match label.as_str() {
                    "Recipient, if it is a token" => "recipient",
                    "Amount (raw integer units)" => "raw amount",
                    "Amount, or token ID for an NFT" => "raw amount or token ID",
                    "To" if before.title.starts_with("Batch call ") => "to",
                    "Native value (wei)" if before.title.starts_with("Batch call ") => {
                        "value (wei)"
                    }
                    _ => continue,
                };
                if let Some((_, new)) = after.fields.iter().find(|(key, _)| key == label) {
                    let compact = |s: &str| {
                        s.trim_end_matches("  (zero address)")
                            .replace([' ', '_'], "")
                    };
                    add(
                        &format!("{} / {name}", before.title),
                        compact(old),
                        compact(new),
                    );
                }
            }
        }
    }
    changes
}
