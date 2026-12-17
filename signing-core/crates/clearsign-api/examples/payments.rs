use clearsign_api::{
    MAX_RECORD_BYTES,
    payments::{MAX_PLAN_BYTES, check_payments},
};
use std::{fs::File, io::Read, process::ExitCode};

fn read(path: &str, limit: usize) -> Result<String, String> {
    let mut text = String::new();
    File::open(path)
        .map_err(|e| e.to_string())?
        .take(limit.saturating_add(1) as u64)
        .read_to_string(&mut text)
        .map_err(|e| e.to_string())?;
    if text.len() > limit {
        return Err("file too large".into());
    }
    Ok(text)
}

fn main() -> Result<ExitCode, String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [plan, record] = args.as_slice() else {
        return Err("usage: payments PLAN.json SAFE.json".into());
    };
    let report = check_payments(
        &read(plan, MAX_PLAN_BYTES)?,
        &read(record, MAX_RECORD_BYTES)?,
    )?;
    println!(
        "{}",
        serde_json::to_string_pretty(&report).map_err(|e| e.to_string())?
    );
    Ok(if !report.changes.is_empty() {
        ExitCode::from(3)
    } else if matches!(report.candidate.severity.as_str(), "blind" | "critical") {
        ExitCode::from(2)
    } else {
        ExitCode::SUCCESS
    })
}
