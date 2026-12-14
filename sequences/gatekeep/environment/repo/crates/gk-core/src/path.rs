//! Request paths. The normalize slot runs every request path through `normalize_v1` before it
//! routes; ADR 0004 describes the canonical form the gateway is meant to apply.
use percent_encoding::percent_decode_str;

/// Version 1 of the gateway's path normalization (2023): percent-decodes the path and collapses
/// repeated `/`.
pub fn normalize_v1(raw: &str) -> String {
    let decoded = percent_decode_str(raw).decode_utf8_lossy().into_owned();
    let mut out = String::with_capacity(decoded.len());
    let mut last_slash = false;
    for ch in decoded.chars() {
        if ch == '/' {
            if last_slash {
                continue;
            }
            last_slash = true;
        } else {
            last_slash = false;
        }
        out.push(ch);
    }
    if out.is_empty() {
        out.push('/');
    }
    out
}
