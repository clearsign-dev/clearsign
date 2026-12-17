//! The reviewer, compiled for a browser.
//!
//! The point of this crate is that the desktop application and the command-line
//! tool are the same reviewer. A window that re-implemented any of this in
//! JavaScript would be a second opinion about what a transaction does, and two
//! opinions is exactly the situation this project exists to remove.
//!
//! So the window does no decoding. It hands over the bytes of a JSON file and
//! gets back a finished review, a hash, and a verdict — all computed by the same
//! code the CLI runs and the same code the audited crates contain.
//!
//! ## The interface
//!
//! No bindings generator, no JavaScript dependency tree. Exported functions
//! share a length-prefixed buffer:
//!
//! - `cs_alloc(len)` gives the caller somewhere to write input
//! - `cs_review(ptr, len, chain_id, version)` returns `[u32 length][UTF-8 JSON]`
//! - `cs_compare(left, left_len, right, right_len, chain_id, version)` returns the same format
//! - `cs_payments(plan, plan_len, record, record_len)` checks a payment plan
//! - `cs_free(ptr, len)` gives the memory back
//!
//! Everything runs inside the WebAssembly sandbox on the machine doing the
//! looking. There is no network call in this crate, and nothing to configure.

use std::alloc::{Layout, alloc, dealloc};

mod payments;

/// Reserve `len` bytes for the caller to write into.
///
/// # Safety
/// The caller must eventually pass the same pointer and length to [`cs_free`],
/// and must not write outside the range.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn cs_alloc(len: usize) -> *mut u8 {
    let Ok(layout) = Layout::from_size_align(len.max(1), 1) else {
        return core::ptr::null_mut();
    };
    // SAFETY: the layout has a non-zero size.
    unsafe { alloc(layout) }
}

/// Release memory from [`cs_alloc`], [`cs_review`] or [`cs_compare`].
///
/// # Safety
/// `ptr` must have come from this module with the same `len`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn cs_free(ptr: *mut u8, len: usize) {
    if ptr.is_null() {
        return;
    }
    let Ok(layout) = Layout::from_size_align(len.max(1), 1) else {
        return;
    };
    // SAFETY: the caller guarantees this pointer came from cs_alloc with this length.
    unsafe { dealloc(ptr, layout) }
}

/// Review a Safe transaction given as JSON.
///
/// `chain_id` of 0 means "not given". `version` is 0 for "work it out", 1 for
/// v1.1.x/v1.2.0, 3 for v1.3.0 and later. Other options are refused.
///
/// Returns a pointer to `[u32 little-endian length][UTF-8 JSON]`, or null if the
/// result could not be built at all.
///
/// # Safety
/// `ptr` must point to `len` readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn cs_review(
    ptr: *const u8,
    len: usize,
    chain_id: u64,
    version: u32,
) -> *mut u8 {
    if ptr.is_null() {
        return core::ptr::null_mut();
    }
    // SAFETY: the caller guarantees `ptr` is valid for `len` bytes.
    let bytes = unsafe { core::slice::from_raw_parts(ptr, len) };
    let response = match core::str::from_utf8(bytes) {
        Ok(json) => clearsign_api::review_safe_json(json, chain_id, version),
        Err(_) => clearsign_api::ReviewResponse::refusal("that file is not valid text"),
    };
    let Ok(body) = serde_json::to_string(&response) else {
        return core::ptr::null_mut();
    };
    respond(&body)
}

/// Compare two Safe records with the options and reply layout of [`cs_review`].
///
/// # Safety
/// Each non-null pointer must point to its indicated number of readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn cs_compare(
    left_ptr: *const u8,
    left_len: usize,
    right_ptr: *const u8,
    right_len: usize,
    chain_id: u64,
    version: u32,
) -> *mut u8 {
    if left_ptr.is_null() || right_ptr.is_null() {
        return core::ptr::null_mut();
    }
    let response = if left_len > clearsign_api::MAX_RECORD_BYTES
        || right_len > clearsign_api::MAX_RECORD_BYTES
    {
        clearsign_api::CompareResponse::refusal("a Safe record exceeds the size limit")
    } else {
        // SAFETY: the caller guarantees both ranges are readable. Neither is mutated.
        let left = unsafe { core::slice::from_raw_parts(left_ptr, left_len) };
        let right = unsafe { core::slice::from_raw_parts(right_ptr, right_len) };
        match (core::str::from_utf8(left), core::str::from_utf8(right)) {
            (Ok(a), Ok(b)) => clearsign_api::compare_safe_json(a, b, chain_id, version),
            (Err(_), _) => clearsign_api::CompareResponse::refusal("reference is not valid UTF-8"),
            (_, Err(_)) => clearsign_api::CompareResponse::refusal("candidate is not valid UTF-8"),
        }
    };
    let Ok(body) = serde_json::to_string(&response) else {
        return core::ptr::null_mut();
    };
    respond(&body)
}

/// Write a length-prefixed UTF-8 JSON reply into fresh memory for the caller.
fn respond(text: &str) -> *mut u8 {
    let body = text.as_bytes();
    let Ok(total) = u32::try_from(body.len()) else {
        return core::ptr::null_mut();
    };
    let Some(size) = body.len().checked_add(4) else {
        return core::ptr::null_mut();
    };
    let Ok(layout) = Layout::from_size_align(size, 1) else {
        return core::ptr::null_mut();
    };
    // SAFETY: size is non-zero because of the four-byte prefix.
    let out = unsafe { alloc(layout) };
    if out.is_null() {
        return out;
    }
    // SAFETY: `out` is valid for `size` bytes, and the two writes cover exactly
    // the prefix and the body without overlapping.
    unsafe {
        core::ptr::copy_nonoverlapping(total.to_le_bytes().as_ptr(), out, 4);
        core::ptr::copy_nonoverlapping(body.as_ptr(), out.add(4), body.len());
    }
    out
}
