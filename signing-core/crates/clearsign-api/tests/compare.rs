use clearsign::{hex, keccak::keccak256};
use clearsign_api::{
    API_VERSION, CompareResponse, FieldChange, MAX_RECORD_BYTES, compare_safe_json,
    compare_safe_json_string, review_safe_json,
};
use serde_json::{Value, json};

const BYBIT: &str = include_str!("../../clearsign-cli/tests/fixtures/bybit-safe-tx.json");
const SAFE: &str = "0x1111111111111111111111111111111111111111";
const TO: &str = "0x2222222222222222222222222222222222222222";
const ZERO: &str = "0x0000000000000000000000000000000000000000";
const MULTISEND: &str = "0x40A2aCCbd92BCA938b02010E17A5b8929b49130D";

fn record(overrides: Value) -> Value {
    let mut tx = json!({
        "safe": SAFE, "chainId": 1, "to": TO, "value": "42", "operation": 0,
        "data": null, "safeTxGas": 100, "baseGas": 21, "gasPrice": "0",
        "gasToken": ZERO, "refundReceiver": ZERO, "nonce": 7
    });
    if let (Value::Object(fields), Value::Object(extra)) = (&mut tx, overrides) {
        fields.extend(extra);
    }
    tx
}

fn change(field: &str, before: &str, after: &str) -> FieldChange {
    FieldChange {
        field: field.into(),
        before: before.into(),
        after: after.into(),
    }
}

fn assert_changes(left: &Value, right: &Value, version: u32, expected: &[FieldChange]) {
    let (left, right) = (left.to_string(), right.to_string());
    let result = compare_safe_json(&left, &right, 0, version);
    assert!(result.ok, "{:?}", result.message);
    assert_eq!(result.api_version, API_VERSION);
    assert_eq!(result.message, None);
    assert_eq!(result.changes.as_deref(), Some(expected));
    assert_eq!(result.reference, Some(review_safe_json(&left, 0, version)));
    assert_eq!(result.candidate, Some(review_safe_json(&right, 0, version)));
}

#[test]
fn each_transaction_field_changes_independently() {
    let base = record(json!({}));
    let large = "18446744073709551617";
    for (field, value, before, after) in [
        ("safe", json!(TO), SAFE, TO),
        ("chainId", json!(137), "1", "137"),
        ("to", json!(MULTISEND.to_lowercase()), TO, MULTISEND),
        ("value", json!(large), "42", large),
        ("operation", json!("1"), "CALL", "DELEGATECALL"),
        ("data", json!("0xABCD"), "0x", "0xabcd"),
        ("safeTxGas", json!(101), "100", "101"),
        ("baseGas", json!(22), "21", "22"),
        ("gasPrice", json!("123"), "0", "123"),
        ("gasToken", json!(TO), ZERO, TO),
        ("refundReceiver", json!(SAFE), ZERO, SAFE),
        ("nonce", json!(8), "7", "8"),
    ] {
        let candidate = record(json!({field: value}));
        assert_changes(&base, &candidate, 3, &[change(field, before, after)]);
    }
}

#[test]
fn equivalent_encodings_and_service_metadata_do_not_change_the_transaction() {
    let wrapped = json!({
        "count": 1, "countUniqueNonce": 1, "next": null, "previous": null,
        "results": [record(json!({
            "chainId": "1", "value": 42, "data": "0x", "nonce": "7",
            "dataDecoded": {"method": "transfer"}, "isExecuted": true
        }))]
    });
    assert_changes(&record(json!({})), &wrapped, 3, &[]);
}

#[test]
fn matching_critical_records_keep_both_reviews_and_acknowledgements() -> serde_json::Result<()> {
    let text = compare_safe_json_string(BYBIT, BYBIT, 1, 0)?;
    let wire: Value = serde_json::from_str(&text)?;
    assert_eq!(wire.get("apiVersion"), Some(&json!(API_VERSION)));
    assert_eq!(wire.get("changes"), Some(&json!([])));
    assert!(wire.get("message").is_none());
    let result: CompareResponse = serde_json::from_value(wire)?;
    assert!(result.ok);
    let expected = review_safe_json(BYBIT, 1, 0);
    assert_eq!(expected.severity, "critical");
    assert_eq!(expected.hash_confirmed, Some(true));
    for code in ["SAFE_DELEGATECALL", "SIGNATURE_NOT_CHAIN_BOUND"] {
        assert!(expected.must_acknowledge.iter().any(|ack| ack.code == code));
    }
    assert_eq!(result.reference.as_ref(), Some(&expected));
    assert_eq!(result.candidate.as_ref(), Some(&expected));
    Ok(())
}

#[test]
fn each_hash_selects_its_own_domain() -> Result<(), &'static str> {
    let base = record(json!({})).to_string();
    let legacy = review_safe_json(&base, 0, 1)
        .hash
        .ok_or("missing legacy hash")?;
    let modern = review_safe_json(&base, 0, 3)
        .hash
        .ok_or("missing modern hash")?;
    assert_ne!(legacy, modern);
    let left = record(json!({"safeTxHash": legacy}));
    let right = record(json!({"safeTxHash": modern}));
    assert_changes(
        &left,
        &right,
        0,
        &[change("domain", "v1.1.x", "v1.3.0 or later")],
    );

    // Legacy hashes omit the chain ID. Equal hashes must not hide a chain change.
    let other_chain = record(json!({"safeTxHash": legacy, "chainId": 137}));
    assert_changes(&left, &other_chain, 0, &[change("chainId", "1", "137")]);
    Ok(())
}

fn assert_refusal(
    left: &str,
    right: &str,
    chain: u64,
    version: u32,
    reason: &str,
) -> serde_json::Result<()> {
    let text = compare_safe_json_string(left, right, chain, version)?;
    let wire: Value = serde_json::from_str(&text)?;
    let message = wire
        .get("message")
        .and_then(Value::as_str)
        .unwrap_or_default();
    assert!(
        message.starts_with(reason),
        "expected {reason:?}, got {message:?}"
    );
    assert_eq!(
        wire,
        json!({"apiVersion": API_VERSION, "ok": false, "message": message})
    );
    Ok(())
}

#[test]
fn ambiguous_records_are_never_silently_unwrapped() -> serde_json::Result<()> {
    let tx = record(json!({}));
    let good = tx.to_string();
    let separate_domain = record(json!({"domain": {"chainId": 137}}));
    for ambiguous in [
        json!({"results": []}),
        json!({"results": [tx, tx]}),
        json!({"results": [tx], "chainId": 137}),
        record(json!({"results": [record(json!({"nonce": 8}))]})),
        record(json!({"results": null})),
        json!({"results": [record(json!({"results": [tx]}))]}),
        json!({"results": [separate_domain]}),
        separate_domain,
    ] {
        assert_refusal(&good, &ambiguous.to_string(), 0, 3, "candidate: ")?;
    }
    // Build the duplicate keys in the original text, before Value can collapse them.
    let duplicate = good.replacen('{', r#"{"n\u006fnce":8,"#, 1);
    assert_refusal(
        &format!(r#"{{"results":[{duplicate}]}}"#),
        &good,
        0,
        3,
        "reference: not valid JSON: duplicate JSON key",
    )
}

#[test]
fn invalid_inputs_return_only_a_versioned_refusal() -> serde_json::Result<()> {
    let good = record(json!({})).to_string();
    assert_refusal("{", &good, 0, 3, "reference: not valid JSON")?;
    assert_refusal(
        &good,
        &good,
        0,
        0,
        "reference: this file carries no safeTxHash",
    )?;
    assert_refusal(BYBIT, BYBIT, 1, 2, "Safe domain version")?;
    assert_refusal(&good, BYBIT, 1, 3, "candidate: the hash")?;
    assert_refusal(&good, &good, 137, 3, "reference: the file says chain")?;
    for (fields, reason) in [
        (json!({"chainId": 0}), "candidate: a nonzero chain ID"),
        (
            json!({"chainId": null}),
            "candidate: the file does not say which chain",
        ),
        (json!({"operation": 2}), "candidate: operation must be"),
        (json!({"gasToken": null}), "candidate: the file gives"),
        (
            json!({"data": "0x01f"}),
            "candidate: data is not hexadecimal",
        ),
        (
            json!({"safeTxHash": hex::encode_prefixed(&[0; 32])}),
            "candidate: the hash",
        ),
    ] {
        assert_refusal(&good, &record(fields).to_string(), 0, 3, reason)?;
    }
    let oversized = good.clone() + &" ".repeat(MAX_RECORD_BYTES + 1 - good.len());
    assert_refusal(&good, &oversized, 0, 3, "candidate: this record is")
}

// One packed CALL inside multiSend(bytes). The 85-byte header and 68-byte
// transfer are padded to 160 bytes in the enclosing ABI bytes argument.
fn batch(operation: u8, token: u64, value: u64, recipient: u64, amount: u64) -> String {
    let transfer = format!("a9059cbb{recipient:064x}{amount:064x}");
    let packed = format!(
        "{operation:02x}{token:040x}{value:064x}{:064x}{transfer}",
        68
    );
    format!("0x8d80ff0a{:064x}{:064x}{packed:0<320}", 32, 153)
}

fn summary(data: &str) -> Result<String, clearsign::Error> {
    let bytes = hex::decode(data)?;
    Ok(format!(
        "{} bytes, keccak256 {}",
        bytes.len(),
        hex::encode_prefixed(&keccak256(&bytes))
    ))
}

#[test]
fn multisend_reports_inner_transfer_changes_alongside_the_calldata_hash()
-> Result<(), clearsign::Error> {
    let before = batch(0, 1, 0, 0, 1_500_000);
    let after = batch(0, 2, 1_000, 3, 2_500_000);
    let tx = |data: &str| {
        record(json!({
            "operation": 1, "to": MULTISEND, "value": 0, "data": data,
            "dataDecoded": {"method": "approve"}
        }))
    };
    assert_changes(
        &tx(&before),
        &tx(&after),
        3,
        &[
            change("data", &summary(&before)?, &summary(&after)?),
            change(
                "Batch call 1 of 1 / to",
                &format!("0x{:040x}", 1),
                &format!("0x{:040x}", 2),
            ),
            change("Batch call 1 of 1 / value (wei)", "0", "1000"),
            change(
                "Batch call 1 of 1 / recipient",
                ZERO,
                &format!("0x{:040x}", 3),
            ),
            change("Batch call 1 of 1 / raw amount", "1500000", "2500000"),
        ],
    );
    Ok(())
}

#[test]
fn invalid_inner_operation_refuses_the_entire_comparison() -> serde_json::Result<()> {
    let bad = record(json!({
        "operation": 1, "to": MULTISEND, "data": batch(2, 1, 0, 3, 100)
    }));
    assert_refusal(
        &record(json!({})).to_string(),
        &bad.to_string(),
        0,
        3,
        "candidate: operation must be",
    )
}

#[test]
fn opaque_delegatecalls_never_inherit_transfer_annotations() {
    let before = format!("0xa9059cbb{:064x}{:064x}", 1, 10);
    let after = format!("0xa9059cbb{:064x}{:064x}", 2, 20);
    let tx = |operation: u8, data: &str| {
        record(json!({
            "operation": operation, "data": data, "dataDecoded": {"method": "transfer"}
        }))
    };
    let data = change("data", &before, &after);
    assert_changes(
        &tx(0, &before),
        &tx(0, &after),
        3,
        &[
            data.clone(),
            change(
                "Call executed by the Safe / recipient",
                &format!("0x{:040x}", 1),
                &format!("0x{:040x}", 2),
            ),
            change("Call executed by the Safe / raw amount", "10", "20"),
        ],
    );
    assert_changes(&tx(1, &before), &tx(1, &after), 3, &[data]);
}

#[test]
fn transfer_from_preserves_amount_or_token_id_ambiguity() -> Result<(), clearsign::Error> {
    let transfer_from = |n: u64| format!("0x23b872dd{:064x}{:064x}{n:064x}", 1, 2);
    let (before, after) = (transfer_from(1000), transfer_from(1001));
    assert_changes(
        &record(json!({"data": before})),
        &record(json!({"data": after})),
        3,
        &[
            change("data", &summary(&before)?, &summary(&after)?),
            change(
                "Call executed by the Safe / raw amount or token ID",
                "1000",
                "1001",
            ),
        ],
    );
    Ok(())
}
