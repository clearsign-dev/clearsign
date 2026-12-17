//! Compare a separately supplied, ordered payment list with a modern Safe transaction.
//! A successful comparison never authorizes signing or verifies deployed contract code.

use crate::{API_VERSION, FieldChange, ReviewResponse, compare::checked_record, review_response};
use clearsign::{
    Severity, U256,
    abi::Args,
    address::{Address, ZERO, checksummed},
    calls::{Operation, SEL_TRANSFER},
    hex, multisend,
};
use serde::{Deserialize, Serialize};

pub const MAX_PLAN_BYTES: usize = 32 * 1024;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Plan {
    chain_id: u64,
    safe: String,
    nonce: String,
    executor: String,
    payments: Vec<Payment>,
}

#[derive(Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Payment {
    pub token: String,
    pub recipient: String,
    pub amount: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PaymentReport {
    pub api_version: u32,
    pub ok: bool,
    pub chain_id: u64,
    pub changes: Vec<FieldChange>,
    pub payments: Vec<Payment>,
    pub candidate: ReviewResponse,
}

fn address(text: &str) -> Result<String, String> {
    let error = "expected a nonzero 0x address with 40 hex digits";
    if text.len() != 42 || !text.starts_with("0x") {
        return Err(error.into());
    }
    let value: Address = hex::decode(text)
        .map_err(|_| error)?
        .try_into()
        .map_err(|_| error)?;
    if value == ZERO {
        return Err(error.into());
    }
    Ok(checksummed(&value))
}

fn decimal(text: &str) -> Result<(), String> {
    let error = "use unsigned decimal strings in raw units, without leading zeros";
    if text.len() > 78 || U256::from_decimal(text).map_err(|_| error)?.to_decimal() != text {
        return Err(error.into());
    }
    Ok(())
}

fn plan(text: &str) -> Result<Plan, String> {
    if text.len() > MAX_PLAN_BYTES {
        return Err("payment list exceeds 32 KiB".into());
    }
    // Deserialize directly first to reject duplicate keys. Serde also accepts positional
    // arrays for structs, so explicitly check object shapes on the same bounded bytes.
    let mut plan: Plan = serde_json::from_str(text).map_err(|e| format!("payment list: {e}"))?;
    let value: serde_json::Value = serde_json::from_str(text).map_err(|e| e.to_string())?;
    if !value
        .get("payments")
        .and_then(|rows| rows.as_array())
        .is_some_and(|rows| rows.iter().all(|row| row.is_object()))
    {
        return Err("use named fields for the list and each payment".into());
    }
    if plan.chain_id == 0 || !(1..=multisend::MAX_BATCH_CALLS).contains(&plan.payments.len()) {
        return Err("supply a positive chain ID and 1–32 payments".into());
    }
    plan.safe = address(&plan.safe)?;
    decimal(&plan.nonce)?;
    if plan.executor != "direct" {
        plan.executor = address(&plan.executor)?;
    }
    for row in &mut plan.payments {
        row.token = address(&row.token)?;
        row.recipient = address(&row.recipient)?;
        decimal(&row.amount)?;
        if row.amount == "0" {
            return Err("zero payment in list".into());
        }
    }
    Ok(plan)
}

fn transfer(to: &Address, data: &[u8]) -> Result<Payment, String> {
    let error = "expected a canonical ERC-20 transfer with a nonzero token, recipient and amount";
    let args = Args::new(data.strip_prefix(&SEL_TRANSFER).ok_or(error)?);
    args.expect_static_len(2).map_err(|_| error)?;
    let recipient = args.address(0).map_err(|_| error)?;
    let amount = args.uint256(1).map_err(|_| error)?;
    if *to == ZERO || recipient == ZERO || amount.is_zero() {
        return Err(error.into());
    }
    Ok(Payment {
        token: checksummed(to),
        recipient: checksummed(&recipient),
        amount: amount.to_decimal(),
    })
}

/// The list supplies the chain ID. A conflicting record or claimed hash is refused.
/// On success check both the change list and the candidate's findings and hash.
pub fn check_payments(list: &str, record: &str) -> Result<PaymentReport, String> {
    let plan = plan(list)?;
    let reviewed = checked_record(record, plan.chain_id, 3)?;
    let tx = &reviewed.tx;
    if !tx.value.is_zero()
        || !tx.safe_tx_gas.is_zero()
        || !tx.base_gas.is_zero()
        || !tx.gas_price.is_zero()
        || tx.gas_token != ZERO
        || tx.refund_receiver != ZERO
    {
        return Err("payment review requires zero native value, gas and refund fields".into());
    }
    // Every transfer remains BLIND for contract behaviour. Report that finding
    // unchanged alongside the byte comparison. Other blind spots stop extraction.
    if reviewed.review.findings().iter().any(|f| {
        f.severity == Severity::Critical
            || (f.severity == Severity::Blind && f.code != "SELECTOR_IS_NOT_BEHAVIOUR")
    }) {
        return Err("transaction outside payment review, inspect the full Safe record".into());
    }
    let (executor, payments) = match tx.operation {
        0 => ("direct".to_owned(), vec![transfer(&tx.to, &tx.data)?]),
        1 => {
            multisend::lookup(&tx.to, Some(plan.chain_id))
                .map_err(|_| "unknown MultiSend deployment for this chain")?;
            let error = "expected a canonical MultiSend batch of 1–32 transfers";
            let args = Args::new(
                tx.data
                    .strip_prefix(&multisend::SEL_MULTI_SEND)
                    .ok_or(error)?,
            );
            let (packed, end) = args.bytes_at(0, 32).map_err(|_| error)?;
            args.expect_end(end).map_err(|_| error)?;
            let calls = multisend::decode_batch(packed).map_err(|_| error)?;
            if !(1..=multisend::MAX_BATCH_CALLS).contains(&calls.len()) {
                return Err(error.into());
            }
            let mut rows = Vec::with_capacity(calls.len());
            for call in calls {
                if call.operation != Operation::Call || !call.value.is_zero() {
                    return Err("only zero-value CALLs are supported inside payment batches".into());
                }
                rows.push(transfer(&call.to, call.data)?);
            }
            (checksummed(&tx.to), rows)
        }
        _ => return Err("unsupported operation".into()),
    };
    let mut changes = vec![];
    let mut compare = |field: &str, before: &str, after: &str| {
        if before != after {
            changes.push(FieldChange {
                field: field.into(),
                before: before.into(),
                after: after.into(),
            });
        }
    };
    compare("safe", &plan.safe, &checksummed(&tx.safe));
    compare("nonce", &plan.nonce, &tx.nonce.to_decimal());
    compare("executor", &plan.executor, &executor);
    for i in 0..payments.len().max(plan.payments.len()) {
        let before = plan.payments.get(i);
        let after = payments.get(i);
        let row = format!("Payment {}", i.saturating_add(1));
        for (name, left, right) in [
            ("token", before.map(|p| &p.token), after.map(|p| &p.token)),
            (
                "recipient",
                before.map(|p| &p.recipient),
                after.map(|p| &p.recipient),
            ),
            (
                "amount",
                before.map(|p| &p.amount),
                after.map(|p| &p.amount),
            ),
        ] {
            compare(
                &format!("{row} · {name}"),
                left.map_or("absent", String::as_str),
                right.map_or("absent", String::as_str),
            );
        }
    }
    Ok(PaymentReport {
        api_version: API_VERSION,
        ok: true,
        chain_id: plan.chain_id,
        changes,
        payments,
        candidate: review_response(reviewed),
    })
}
