use clearsign_native::{
    ERR_INPUT_TOO_LARGE, ERR_INVALID_UTF8, ERR_NULL_INPUT, ERR_NULL_OUTPUT, ERR_OUTPUT_TOO_SMALL,
    clearsign_api_version, clearsign_check_payments_json, clearsign_max_plan_bytes,
    clearsign_max_record_bytes,
};
use serde_json::{Value, json};
use std::ptr::{null, null_mut};

const LIST: &str = include_str!("../../clearsign-api/examples/payments.json");
const RECORD: &str = include_str!("../../clearsign-api/examples/safe-250.json");
type TestResult<T = ()> = Result<T, Box<dyn std::error::Error>>;

fn call(list: &[u8], record: &[u8], output: Option<&mut [u8]>) -> isize {
    let (out, capacity) = output.map_or((null_mut(), 0), |buf| (buf.as_mut_ptr(), buf.len()));
    // SAFETY: the slices are live, and the optional output is exclusively borrowed.
    unsafe {
        clearsign_check_payments_json(
            list.as_ptr(),
            list.len(),
            record.as_ptr(),
            record.len(),
            out,
            capacity,
        )
    }
}

fn check(list: &str, record: &str) -> TestResult<Value> {
    let (list, record) = (list.as_bytes(), record.as_bytes());
    let needed = call(list, record, None);
    assert!(needed > 0, "unexpected boundary result {needed}");
    let mut bytes = vec![0; usize::try_from(needed)?];
    assert_eq!(call(list, record, Some(&mut bytes)), needed);
    Ok(serde_json::from_slice(&bytes)?)
}

#[test]
fn public_batch_preserves_the_full_candidate_and_differences() -> TestResult {
    let reply = check(LIST, RECORD)?;
    assert_eq!(clearsign_api_version(), 1);
    assert_eq!(reply.get("apiVersion"), Some(&json!(1)));
    assert_eq!(reply.get("ok"), Some(&json!(true)));
    assert_eq!(reply.get("chainId"), Some(&json!("1")));
    assert_eq!(reply.get("changes"), Some(&json!([])));
    assert_eq!(
        reply
            .get("payments")
            .and_then(Value::as_array)
            .map(Vec::len),
        Some(4)
    );
    assert_eq!(
        reply.pointer("/payments/0/amount"),
        Some(&json!("5500000000"))
    );
    let candidate = reply.get("candidate").ok_or("missing candidate")?;
    assert_eq!(
        *candidate,
        serde_json::to_value(clearsign_api::review_safe_json(RECORD, 1, 3))?
    );
    assert_eq!(candidate.get("severity"), Some(&json!("blind")));
    assert_eq!(candidate.get("hashConfirmed"), Some(&json!(true)));
    assert_eq!(
        candidate.get("hash"),
        Some(&json!(
            "0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb"
        ))
    );
    assert_eq!(
        candidate.pointer("/mustAcknowledge/0/code"),
        Some(&json!("SELECTOR_IS_NOT_BEHAVIOUR"))
    );

    let changed = check(&LIST.replacen("5500000000", "5500000001", 1), RECORD)?;
    assert_eq!(changed.get("candidate"), Some(candidate));
    assert_eq!(changed.get("payments"), reply.get("payments"));
    assert_eq!(
        changed.get("changes"),
        Some(&json!([{
            "field": "Payment 1 · amount", "before": "5500000001", "after": "5500000000"
        }]))
    );
    Ok(())
}

#[test]
fn full_u64_chain_id_survives_a_direct_transfer() -> TestResult {
    let recipient = "75d91395cd36f24f990bbde69993cb20b96ecfa6";
    let token = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48";
    let mut tx: Value = serde_json::from_str(RECORD)?;
    let fields = tx.as_object_mut().ok_or("record")?;
    fields.remove("safeTxHash");
    fields.insert("operation".into(), json!(0));
    fields.insert("to".into(), json!(token));
    fields.insert(
        "data".into(),
        json!(format!("0xa9059cbb{:024}{recipient}{:064x}", 0, 1)),
    );
    let list = json!({
        "chainId": u64::MAX, "safe": tx.get("safe"), "nonce": "250", "executor": "direct",
        "payments": [{"token": token, "recipient": format!("0x{recipient}"), "amount": "1"}]
    });
    let record = tx.to_string();
    let reply = check(&list.to_string(), &record)?;
    assert_eq!(reply.get("chainId"), Some(&json!("18446744073709551615")));
    assert_eq!(reply.get("changes"), Some(&json!([])));
    assert_eq!(
        reply.pointer("/candidate/hashConfirmed"),
        Some(&json!(false))
    );
    let expected = clearsign_api::review_safe_json(&record, u64::MAX, 3);
    assert_eq!(
        reply.get("candidate"),
        Some(&serde_json::to_value(expected)?)
    );
    Ok(())
}

#[test]
fn refusals_preserve_duplicate_keys_hash_conflicts_and_embedded_nuls() -> TestResult {
    for (list, record) in [
        (LIST.replacen('{', r#"{"nonce":"250","#, 1), RECORD.into()),
        (LIST.into(), RECORD.replacen('{', r#"{"nonce":250,"#, 1)),
        (LIST.into(), RECORD.replacen("b96ecfa6", "b96ecfa7", 1)),
        (LIST.replace("5500000000", "05500000000"), RECORD.into()),
        (format!("{LIST}\0ignored"), RECORD.into()),
        (LIST.into(), format!("{RECORD}\0ignored")),
        (String::new(), RECORD.into()),
        (LIST.into(), String::new()),
    ] {
        let reply = check(&list, &record)?;
        let Err(message) = clearsign_api::payments::check_payments(&list, &record) else {
            return Err("expected a refused fixture".into());
        };
        assert_eq!(
            reply,
            serde_json::to_value(clearsign_api::ReviewResponse::refusal(message))?
        );
        assert_eq!(reply.get("apiVersion"), Some(&json!(1)));
        assert_eq!(reply.get("ok"), Some(&json!(false)));
        assert_eq!(reply.get("severity"), Some(&json!("refused")));
        for field in ["candidate", "changes", "payments", "hash", "chainId"] {
            assert!(reply.get(field).is_none(), "{field} in refusal");
        }
    }
    Ok(())
}

#[test]
fn both_byte_limits_are_inclusive_and_checked_before_reading() -> TestResult {
    let (plan_max, record_max) = (clearsign_max_plan_bytes(), clearsign_max_record_bytes());
    assert_eq!((plan_max, record_max), (32 * 1024, 1024 * 1024));
    let pad = |text: &str, limit: usize| {
        let mut bytes = text.as_bytes().to_vec();
        bytes.resize(limit, b' ');
        String::from_utf8(bytes)
    };
    let list = pad(LIST, plan_max)?;
    let record = pad(RECORD, record_max)?;
    assert_eq!(check(&list, &record)?, check(LIST, RECORD)?);
    for (l, r) in [
        (plan_max.saturating_add(1), 1),
        (1, record_max.saturating_add(1)),
    ] {
        // SAFETY: the ABI checks both lengths before inspecting either input.
        let code = unsafe { clearsign_check_payments_json(null(), l, null(), r, null_mut(), 0) };
        assert_eq!(code, ERR_INPUT_TOO_LARGE);
    }
    Ok(())
}

#[test]
fn invalid_utf8_and_null_pointers_are_boundary_errors() {
    assert_eq!(call(&[0xff], RECORD.as_bytes(), None), ERR_INVALID_UTF8);
    assert_eq!(call(LIST.as_bytes(), &[0xff], None), ERR_INVALID_UTF8);
    // SAFETY: null inputs are checked before dereferencing. All calls are queries.
    unsafe {
        for (l, r) in [(1, 0), (0, 1)] {
            assert_eq!(
                clearsign_check_payments_json(null(), l, null(), r, null_mut(), 0),
                ERR_NULL_INPUT
            );
        }
        assert_eq!(
            clearsign_check_payments_json(null(), 0, null(), 0, null_mut(), 0),
            call(&[], &[], None)
        );
        assert_eq!(
            clearsign_check_payments_json(null(), 0, null(), 0, null_mut(), 1),
            ERR_NULL_OUTPUT
        );
    }
}

#[test]
fn no_partial_output_or_trailing_nul() -> TestResult {
    let (list, record) = (LIST.as_bytes(), RECORD.as_bytes());
    let needed = call(list, record, None);
    let size = usize::try_from(needed)?;
    let mut buffer = vec![0xa5; size.saturating_add(1)];
    let short = buffer
        .get_mut(..size.saturating_sub(1))
        .ok_or("short buffer")?;
    assert_eq!(call(list, record, Some(short)), ERR_OUTPUT_TOO_SMALL);
    assert!(buffer.iter().all(|b| *b == 0xa5));
    assert_eq!(call(list, record, Some(&mut buffer)), needed);
    assert_eq!(buffer.pop(), Some(0xa5));
    assert_eq!(
        serde_json::from_slice::<Value>(&buffer)?,
        check(LIST, RECORD)?
    );
    Ok(())
}
