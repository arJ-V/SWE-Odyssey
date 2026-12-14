//! The wire format (ADR 0013). An HTTP sink receives one batch per request,
//! `{"source": "gatekeep", "tenant", "first_id", "last_id", "entries": [Entry, ...]}`; a file sink
//! gets one entry per line (JSON Lines), the same objects. Neither has a field an entry does not
//! carry (entry.rs). The relay converts to what each SIEM ingests (CEF, a vendor's HEC events).
use crate::entry::Entry;
use serde_json::json;

pub const CONTENT_TYPE: &str = "application/json";

/// The body of one HTTP delivery.
pub fn batch(tenant: &str, entries: &[Entry]) -> String {
    let first = entries.first().map(|e| e.id).unwrap_or(0);
    let last = entries.last().map(|e| e.id).unwrap_or(0);
    json!({"source": "gatekeep", "tenant": tenant, "first_id": first, "last_id": last, "entries": entries}).to_string()
}

/// One line per entry, each ending in `\n`.
pub fn lines(entries: &[Entry]) -> String {
    let mut out = String::new();
    for e in entries {
        out.push_str(&serde_json::to_string(e).unwrap_or_default());
        out.push('\n');
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(id: i64, detail: &str) -> Entry {
        Entry::from_columns(id, "limit".into(), "t-acme".into(), "2026-02-24T10:00:00Z".into(), "gk-abc".into(), detail.into(), r#"{"retry_after_s":3}"#)
    }

    #[test]
    fn a_batch_names_its_ids_and_carries_the_entries() {
        let body = batch("t-acme", &[entry(5, "slow down"), entry(9, "")]);
        let v: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert_eq!((v["first_id"].as_i64(), v["last_id"].as_i64()), (Some(5), Some(9)));
        assert_eq!(v["tenant"], "t-acme");
        assert_eq!(v["entries"][1]["fields"]["retry_after_s"], 3);
    }

    #[test]
    fn lines_are_one_entry_each_even_with_line_ends_inside() {
        let text = lines(&[entry(1, "a"), entry(2, "b\nc")]);
        let parsed: Vec<serde_json::Value> = text.lines().map(|l| serde_json::from_str(l).unwrap()).collect();
        assert_eq!(parsed.len(), 2);
        assert_eq!(parsed[1]["detail"], "b\nc");
    }
}
