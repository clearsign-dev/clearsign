//! Native embedding boundary for iOS, Android and host applications.
//!
//! The caller owns both buffers. Passing a null output pointer with a zero
//! capacity returns the exact number of bytes required, so no Rust allocation
//! crosses a language runtime boundary.

pub const ERR_NULL_INPUT: isize = -1;
pub const ERR_INVALID_UTF8: isize = -2;
pub const ERR_OUTPUT_TOO_SMALL: isize = -3;
pub const ERR_NULL_OUTPUT: isize = -4;
pub const ERR_SERIALIZE: isize = -5;
pub const ERR_LENGTH: isize = -6;
pub const ERR_INPUT_TOO_LARGE: isize = -7;

#[unsafe(no_mangle)]
pub extern "C" fn clearsign_max_record_bytes() -> usize {
    clearsign_api::MAX_RECORD_BYTES
}

#[unsafe(no_mangle)]
pub extern "C" fn clearsign_max_plan_bytes() -> usize {
    clearsign_api::payments::MAX_PLAN_BYTES
}

#[unsafe(no_mangle)]
pub extern "C" fn clearsign_api_version() -> u32 {
    clearsign_api::API_VERSION
}

// Only transform the result. The reviewer needs the original texts, including
// duplicate keys, and JavaScript needs the full u64 chain ID as decimal text.
fn payment_response(list: &str, record: &str) -> Result<String, isize> {
    match clearsign_api::payments::check_payments(list, record) {
        Ok(report) => {
            let mut body = serde_json::to_value(&report).map_err(|_| ERR_SERIALIZE)?;
            let chain = body.get_mut("chainId").ok_or(ERR_SERIALIZE)?;
            *chain = serde_json::Value::String(report.chain_id.to_string());
            serde_json::to_string(&body)
        }
        Err(message) => serde_json::to_string(&clearsign_api::ReviewResponse::refusal(message)),
    }
    .map_err(|_| ERR_SERIALIZE)
}

/// Review one Safe transaction record and write UTF-8 JSON into `output`.
///
/// Call first with `output = NULL` and `output_capacity = 0` to obtain the
/// required byte count. The response is not NUL terminated.
///
/// # Safety
/// `input` must point to `input_length` readable bytes. When non-null, `output`
/// must point to `output_capacity` writable bytes and must not overlap input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clearsign_review_safe_json(
    input: *const u8,
    input_length: usize,
    chain_id: u64,
    version: u32,
    output: *mut u8,
    output_capacity: usize,
) -> isize {
    if input_length > clearsign_api::MAX_RECORD_BYTES {
        return ERR_INPUT_TOO_LARGE;
    }
    // SAFETY: the input is bounded and remains readable for this call.
    let json_text = match unsafe { input_text(input, input_length) } {
        Ok(text) => text,
        Err(code) => return code,
    };
    let Ok(response) = clearsign_api::review_safe_json_string(json_text, chain_id, version) else {
        return ERR_SERIALIZE;
    };
    // SAFETY: the caller supplies the output buffer described above.
    unsafe { write_response(&response, output, output_capacity) }
}

/// Check an original UTF-8 payment list against an original UTF-8 Safe record.
/// Returns a v1 payment report (decimal string chainId) or v1 refusal, using
/// the same byte-count query and negative boundary errors as the review API.
///
/// # Safety
/// Both lengths are checked before either pointer is read. Within the limits,
/// each non-null input must be readable for its length for the entire call.
/// A null input is accepted only for length zero. Non-null output must be
/// writable for output_capacity bytes and must not overlap either input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clearsign_check_payments_json(
    list: *const u8,
    list_length: usize,
    record: *const u8,
    record_length: usize,
    output: *mut u8,
    output_capacity: usize,
) -> isize {
    if list_length > clearsign_api::payments::MAX_PLAN_BYTES
        || record_length > clearsign_api::MAX_RECORD_BYTES
    {
        return ERR_INPUT_TOO_LARGE;
    }
    // SAFETY: both inputs are bounded and remain readable for this call.
    let list = match unsafe { input_text(list, list_length) } {
        Ok(text) => text,
        Err(code) => return code,
    };
    // SAFETY: same as for the list.
    let record = match unsafe { input_text(record, record_length) } {
        Ok(text) => text,
        Err(code) => return code,
    };
    let response = match payment_response(list, record) {
        Ok(response) => response,
        Err(code) => return code,
    };
    // SAFETY: the caller supplies the output buffer described above.
    unsafe { write_response(&response, output, output_capacity) }
}

/// # Safety
/// A non-null input must be valid for a shared slice of length `len` for 'a.
unsafe fn input_text<'a>(input: *const u8, len: usize) -> Result<&'a str, isize> {
    if len == 0 {
        return Ok("");
    }
    if input.is_null() {
        return Err(ERR_NULL_INPUT);
    }
    // SAFETY: the caller guarantees a readable slice and we checked for null.
    let bytes = unsafe { core::slice::from_raw_parts(input, len) };
    core::str::from_utf8(bytes).map_err(|_| ERR_INVALID_UTF8)
}

/// # Safety
/// Non-null output must be writable for output_capacity bytes and disjoint
/// from response.
unsafe fn write_response(response: &str, output: *mut u8, output_capacity: usize) -> isize {
    let bytes = response.as_bytes();
    let Ok(length) = isize::try_from(bytes.len()) else {
        return ERR_LENGTH;
    };

    if output.is_null() {
        return if output_capacity == 0 {
            length
        } else {
            ERR_NULL_OUTPUT
        };
    }
    if output_capacity < bytes.len() {
        return ERR_OUTPUT_TOO_SMALL;
    }
    // SAFETY: the caller promises a writable, non-overlapping output buffer;
    // the capacity check above proves that every byte fits.
    unsafe { core::ptr::copy_nonoverlapping(bytes.as_ptr(), output, bytes.len()) };
    length
}

#[cfg(target_os = "android")]
mod android {
    use jni::{
        JNIEnv,
        objects::{JCharArray, JObject, JString},
        sys::{jint, jstring},
    };

    #[unsafe(no_mangle)]
    pub extern "system" fn Java_dev_clearsign_core_ClearSignNativeBridge_apiVersion<'local>(
        _env: JNIEnv<'local>,
        _object: JObject<'local>,
    ) -> jint {
        clearsign_api::API_VERSION as jint
    }

    /// JNI adapter used by the Expo module. The response remains the same
    /// versioned JSON returned by the C ABI and WebAssembly boundary.
    #[unsafe(no_mangle)]
    pub extern "system" fn Java_dev_clearsign_core_ClearSignNativeBridge_reviewSafeJson<'local>(
        mut env: JNIEnv<'local>,
        _object: JObject<'local>,
        input: JString<'local>,
        chain_id: JString<'local>,
        version: jint,
    ) -> jstring {
        let Ok(input) = env.get_string(&input).map(|value| String::from(value)) else {
            return core::ptr::null_mut();
        };
        let Ok(chain_id) = env.get_string(&chain_id).map(|value| String::from(value)) else {
            return core::ptr::null_mut();
        };
        let response = if input.len() > clearsign_api::MAX_RECORD_BYTES {
            clearsign_api::ReviewResponse::refusal(format!(
                "this record is {} bytes; the limit is {}",
                input.len(),
                clearsign_api::MAX_RECORD_BYTES
            ))
        } else {
            match chain_id.parse::<u64>() {
                Ok(chain_id) => clearsign_api::review_safe_json(&input, chain_id, version as u32),
                Err(_) => clearsign_api::ReviewResponse::refusal(
                    "chain ID must be a whole, non-negative number",
                ),
            }
        };
        let Ok(response) = serde_json::to_string(&response) else {
            return core::ptr::null_mut();
        };
        match env.new_string(response) {
            Ok(value) => value.into_raw(),
            Err(_) => core::ptr::null_mut(),
        }
    }

    // Read UTF-16 code units directly. The modified UTF-8 conversion used by
    // JavaStr can replace unpaired surrogates, changing the submitted JSON.
    fn payment_input(
        env: &mut JNIEnv<'_>,
        value: &JString<'_>,
        limit: usize,
    ) -> Result<String, &'static str> {
        const INVALID: &str = "Invalid payment input string.";
        const TOO_LARGE: &str = "Payment input exceeds the review limit.";
        let length = env
            .call_method(value, "length", "()I", &[])
            .and_then(|v| v.i())
            .map_err(|_| INVALID)?;
        let length = usize::try_from(length).map_err(|_| INVALID)?;
        if length > limit {
            return Err(TOO_LARGE);
        }
        let chars = env
            .call_method(value, "toCharArray", "()[C", &[])
            .and_then(|v| v.l())
            .map_err(|_| INVALID)?;
        let mut units = vec![0; length];
        env.get_char_array_region(JCharArray::from(chars), 0, &mut units)
            .map_err(|_| INVALID)?;
        let text = String::from_utf16(&units).map_err(|_| INVALID)?;
        if text.len() > limit {
            return Err(TOO_LARGE);
        }
        Ok(text)
    }

    #[unsafe(no_mangle)]
    pub extern "system" fn Java_dev_clearsign_core_ClearSignNativeBridge_checkPayments<'local>(
        mut env: JNIEnv<'local>,
        _object: JObject<'local>,
        list: JString<'local>,
        record: JString<'local>,
    ) -> jstring {
        let result = (|| {
            let list = payment_input(&mut env, &list, clearsign_api::payments::MAX_PLAN_BYTES)?;
            let record = payment_input(&mut env, &record, clearsign_api::MAX_RECORD_BYTES)?;
            let response =
                super::payment_response(&list, &record).map_err(|_| "Payment response failed.")?;
            env.new_string(response)
                .map_err(|_| "Payment response conversion failed.")
        })();
        match result {
            Ok(value) => value.into_raw(),
            Err(message) => {
                if matches!(env.exception_check(), Ok(false)) {
                    let _ = env.throw_new("java/lang/IllegalArgumentException", message);
                }
                core::ptr::null_mut()
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const BYBIT: &[u8] = include_bytes!("../../clearsign-cli/tests/fixtures/bybit-safe-tx.json");

    fn review(input: &[u8]) -> Result<String, isize> {
        // SAFETY: input is a live slice, and the first call does not write.
        let needed = unsafe {
            clearsign_review_safe_json(input.as_ptr(), input.len(), 1, 0, core::ptr::null_mut(), 0)
        };
        let size = usize::try_from(needed).map_err(|_| needed)?;
        let mut output = vec![0; size];
        // SAFETY: both slices remain live and do not overlap.
        let written = unsafe {
            clearsign_review_safe_json(
                input.as_ptr(),
                input.len(),
                1,
                0,
                output.as_mut_ptr(),
                output.len(),
            )
        };
        if written != needed {
            return Err(written);
        }
        String::from_utf8(output).map_err(|_| ERR_INVALID_UTF8)
    }

    #[test]
    fn native_boundary_returns_the_versioned_bybit_verdict() -> Result<(), String> {
        let text = review(BYBIT).map_err(|code| format!("native review failed: {code}"))?;
        let expected = clearsign_api::review_safe_json_string(
            core::str::from_utf8(BYBIT).map_err(|error| error.to_string())?,
            1,
            0,
        )
        .map_err(|error| error.to_string())?;
        assert_eq!(text, expected);
        assert!(text.contains("SAFE_DELEGATECALL"));
        Ok(())
    }

    #[test]
    fn query_mode_and_small_buffers_fail_closed() {
        let mut byte = 0u8;
        // SAFETY: input and one-byte output are valid and do not overlap.
        let result =
            unsafe { clearsign_review_safe_json(BYBIT.as_ptr(), BYBIT.len(), 1, 0, &mut byte, 1) };
        assert_eq!(result, ERR_OUTPUT_TOO_SMALL);
    }

    #[test]
    fn invalid_utf8_is_refused_before_parsing() {
        let input = [0xff];
        // SAFETY: input is a live one-byte slice; query mode performs no write.
        let result = unsafe {
            clearsign_review_safe_json(input.as_ptr(), input.len(), 1, 0, core::ptr::null_mut(), 0)
        };
        assert_eq!(result, ERR_INVALID_UTF8);
    }

    #[test]
    fn oversized_input_is_refused_before_the_pointer_is_read() {
        // SAFETY: the length guard returns before it creates a slice from this
        // deliberately invalid non-null pointer.
        let result = unsafe {
            clearsign_review_safe_json(
                core::ptr::dangling(),
                clearsign_api::MAX_RECORD_BYTES.saturating_add(1),
                1,
                0,
                core::ptr::null_mut(),
                0,
            )
        };
        assert_eq!(result, ERR_INPUT_TOO_LARGE);
    }

    #[test]
    fn empty_input_reaches_the_parser_and_returns_a_refusal() -> Result<(), String> {
        let text = review(&[]).map_err(|code| format!("native review failed: {code}"))?;
        assert!(text.contains("\"ok\":false"));
        assert!(text.contains("not valid JSON"));
        Ok(())
    }
}
