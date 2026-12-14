//! Path normalization. normalize_v1 is the legacy one (decodes every escape, resolves no dot
//! segment); canonicalize follows ADR 0004.
use percent_encoding::percent_decode_str;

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
    out
}

#[derive(Debug, PartialEq, Eq)]
pub enum PathError {
    EncodedSeparator,
    EncodedDot,
    AboveRoot,
    BadEscape,
}

fn unreserved(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~')
}

pub fn canonicalize(raw: &str, keep_encoded_slash: bool) -> Result<String, PathError> {
    let bytes = raw.as_bytes();
    let mut segs: Vec<String> = Vec::new();
    let mut cur = String::new();
    let mut i = 0;
    let mut encoded_dot_only = true;
    let push = |segs: &mut Vec<String>, cur: &mut String, dot: bool| -> Result<(), PathError> {
        match cur.as_str() {
            "" => {}
            "." => {
                if dot {
                    return Err(PathError::EncodedDot);
                }
            }
            ".." => {
                if dot {
                    return Err(PathError::EncodedDot);
                }
                if segs.pop().is_none() {
                    return Err(PathError::AboveRoot);
                }
            }
            _ => segs.push(std::mem::take(cur)),
        }
        cur.clear();
        Ok(())
    };
    let mut had_escape_dot = false;
    while i < bytes.len() {
        let b = bytes[i];
        if b == b'/' {
            push(&mut segs, &mut cur, had_escape_dot && encoded_dot_only)?;
            had_escape_dot = false;
            encoded_dot_only = true;
            i += 1;
            continue;
        }
        if b == b'%' {
            if i + 2 >= bytes.len() {
                return Err(PathError::BadEscape);
            }
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).map_err(|_| PathError::BadEscape)?;
            let v = u8::from_str_radix(hex, 16).map_err(|_| PathError::BadEscape)?;
            match v {
                b'/' if keep_encoded_slash => cur.push_str("%2F"),
                b'/' | b'\\' | 0 => return Err(PathError::EncodedSeparator),
                b'.' => {
                    had_escape_dot = true;
                    cur.push('.');
                }
                v if unreserved(v) => cur.push(v as char),
                v => cur.push_str(&format!("%{:02X}", v)),
            }
            i += 3;
            continue;
        }
        if b != b'.' {
            encoded_dot_only = false;
        }
        cur.push(b as char);
        i += 1;
    }
    let trailing = raw.ends_with('/') && raw.len() > 1;
    push(&mut segs, &mut cur, had_escape_dot && encoded_dot_only)?;
    let mut out = String::from("/");
    out.push_str(&segs.join("/"));
    if trailing && !segs.is_empty() {
        out.push('/');
    }
    Ok(out)
}
