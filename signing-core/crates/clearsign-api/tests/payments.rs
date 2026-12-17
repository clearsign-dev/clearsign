use clearsign_api::payments::{MAX_PLAN_BYTES, check_payments};
use serde_json::{Value, json};

const PLAN: &str = include_str!("../examples/payments.json");
const RECORD: &str = include_str!("../examples/safe-250.json");
const RECIPIENT: &str = "75d91395cd36f24f990bbde69993cb20b96ecfa6";

#[test]
fn public_batch_agrees_but_behaviour_remains_blind() -> Result<(), String> {
    let r = check_payments(PLAN, RECORD)?;
    assert_eq!(r.payments.len(), 4);
    assert!(r.changes.is_empty());
    assert_eq!(
        r.candidate.hash.as_deref(),
        Some("0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb")
    );
    assert_eq!(r.candidate.hash_confirmed, Some(true));
    assert_eq!(r.candidate.severity, "blind");
    assert!(
        r.candidate
            .must_acknowledge
            .iter()
            .any(|f| f.code == "SELECTOR_IS_NOT_BEHAVIOUR")
    );
    Ok(())
}

fn candidate() -> Result<Value, String> {
    let mut raw: Value = serde_json::from_str(RECORD).map_err(|e| e.to_string())?;
    raw.as_object_mut().ok_or("no record")?.remove("safeTxHash");
    Ok(raw)
}

#[test]
fn single_digit_change_with_and_without_claimed_hash() -> Result<(), String> {
    let changed =
        |record: &str| record.replace(RECIPIENT, "75d91395cd36f24f990bbde69993cb20b96ecfa7");
    assert!(check_payments(PLAN, &changed(RECORD)).is_err());
    let r = check_payments(PLAN, &changed(&candidate()?.to_string()))?;
    assert_eq!(r.candidate.hash_confirmed, Some(false));
    assert_eq!(r.changes.len(), 1);
    assert_eq!(
        r.changes.first().ok_or("no change")?.field,
        "Payment 1 · recipient"
    );
    Ok(())
}

#[test]
fn paid_amounts_and_context_are_exact() -> Result<(), String> {
    for (old, new, field) in [
        ("5500000000", "5500000001", "Payment 1 · amount"),
        ("250", "251", "nonce"),
        ("91c328", "81c328", "safe"),
        ("40A2aC", "50A2aC", "executor"),
        ("a0b869", "b0b869", "Payment 1 · token"),
    ] {
        let r = check_payments(&PLAN.replacen(old, new, 1), RECORD)?;
        assert_eq!(r.changes.first().ok_or("no change")?.field, field);
    }
    Ok(())
}

#[test]
fn detects_added_missing_and_reordered_rows() -> Result<(), String> {
    let mut list: Value = serde_json::from_str(PLAN).map_err(|e| e.to_string())?;
    let mut rows = list
        .get_mut("payments")
        .and_then(Value::as_array_mut)
        .ok_or("rows")?
        .clone();
    let last = rows.pop().ok_or("last")?;
    for (expected, absent) in [(3, "before"), (5, "after"), (4, "neither")] {
        match expected {
            5 => rows.extend([last.clone(), last.clone()]),
            4 => {
                rows.pop();
                rows.reverse();
            }
            _ => {}
        }
        *list.get_mut("payments").ok_or("payments")? = json!(rows);
        let r = check_payments(&list.to_string(), RECORD)?;
        let change = r.changes.first().ok_or("no change")?;
        assert_eq!(change.before == "absent", absent == "before");
        assert_eq!(change.after == "absent", absent == "after");
    }
    Ok(())
}

#[test]
fn refuses_ambiguous_or_invalid_lists() {
    for bad in [
        PLAN.replacen('{', r#"{"chainId":1,"#, 1),
        PLAN.replace("5500000000", "05500000000"),
        PLAN.replace("5500000000", "0"),
        PLAN.replace("5500000000", "5.50"),
        PLAN.replace("5500000000", &"9".repeat(78)),
        PLAN.replace("5500000000", "0x12"),
        PLAN.replace(RECIPIENT, &"0".repeat(40)),
        PLAN.replace("recipient", "customer"),
        PLAN.replacen('{', r#"{"memo":"ok","#, 1),
        PLAN.replace("chainId\": 1", "chainId\": 0"),
        PLAN.replace("chainId\": 1", "chainId\": 10"),
        " ".repeat(MAX_PLAN_BYTES.saturating_add(1)),
    ] {
        assert!(check_payments(&bad, RECORD).is_err());
    }
}

#[test]
fn rejects_conflicting_chain_side_effects_and_unsupported_calls() -> Result<(), String> {
    for (key, value) in [
        ("value", json!("1")),
        ("gasPrice", json!("1")),
        ("safeTxGas", json!(1)),
        ("baseGas", json!(1)),
        ("gasToken", json!(format!("0x{RECIPIENT}"))),
        ("refundReceiver", json!(format!("0x{RECIPIENT}"))),
        ("chainId", json!(10)),
        ("operation", json!(0)),
        ("to", json!(format!("0x{RECIPIENT}"))),
    ] {
        let mut raw = candidate()?;
        raw.as_object_mut()
            .ok_or("no object")?
            .insert(key.into(), value);
        assert!(check_payments(PLAN, &raw.to_string()).is_err(), "{key}");
    }
    let raw = candidate()?.to_string();
    for bad in [
        raw.replacen("a9059cbb", "095ea7b3", 1),
        raw.replacen("00a0b869", "01a0b869", 1),
        raw.replace("8d80ff0a", "8d80ff0a00"),
    ] {
        assert!(check_payments(PLAN, &bad).is_err());
    }
    Ok(())
}

#[test]
fn direct_transfers_and_strict_json_shapes() -> Result<(), String> {
    let mut raw = candidate()?;
    let rec = raw.as_object_mut().ok_or("record")?;
    let token = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48";
    rec.insert("operation".into(), json!(0));
    rec.insert("to".into(), json!(token));
    rec.insert(
        "data".into(),
        json!(format!("0xa9059cbb{:024}{RECIPIENT}{:064x}", 0, 1)),
    );
    let row = json!({"recipient":format!("0x{RECIPIENT}"),"token":token,"amount":"1"});
    let list = |rows: Value| {
        json!({"chainId":1,"safe":rec.get("safe"),"nonce":"250","executor":"direct","payments":rows}).to_string()
    };
    let record = json!(rec).to_string();
    assert!(
        check_payments(&list(json!([row])), &record)?
            .changes
            .is_empty()
    );
    for rows in [
        json!([]),
        json!(vec![row; 33]),
        json!([[token, format!("0x{RECIPIENT}"), "1"]]),
    ] {
        assert!(check_payments(&list(rows), &record).is_err());
    }
    Ok(())
}
