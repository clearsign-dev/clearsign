use clearsign_api::{
    MAX_RECORD_BYTES, ReviewResponse,
    payments::{MAX_PLAN_BYTES, check_payments},
};

/// Compare an independent payment list with a Safe record. Replies use the same
/// length prefix and allocation rules as cs_review.
///
/// # Safety
/// Each non-null pointer must refer to its indicated number of readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn cs_payments(
    list: *const u8,
    list_len: usize,
    record: *const u8,
    record_len: usize,
) -> *mut u8 {
    if list.is_null() || record.is_null() {
        return core::ptr::null_mut();
    }
    let result = if list_len > MAX_PLAN_BYTES || record_len > MAX_RECORD_BYTES {
        Err("input exceeds the payment review size limit".into())
    } else {
        // SAFETY: the caller supplies valid ranges that remain immutable for the call.
        let list = unsafe { core::slice::from_raw_parts(list, list_len) };
        // SAFETY: same caller contract as for the list.
        let record = unsafe { core::slice::from_raw_parts(record, record_len) };
        match (str::from_utf8(list), str::from_utf8(record)) {
            (Ok(a), Ok(b)) => check_payments(a, b),
            _ => Err("both files must be valid UTF-8".into()),
        }
    };
    let body = match result {
        Ok(report) => serde_json::to_string(&report),
        Err(message) => serde_json::to_string(&ReviewResponse::refusal(message)),
    };
    body.map_or(core::ptr::null_mut(), |json| super::respond(&json))
}
