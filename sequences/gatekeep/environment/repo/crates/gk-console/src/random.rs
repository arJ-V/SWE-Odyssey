//! Secrets the console makes: API keys, token keys, the development operator's token, session ids
//! and the CSRF key. All come from the kernel (`/dev/urandom`); nothing here is derived from time
//! or process ids. A failure to read it is an error, never a weaker secret.
use crate::error::ConsoleError;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use std::io::Read;

pub fn bytes(n: usize) -> Result<Vec<u8>, ConsoleError> {
    let mut buf = vec![0u8; n];
    std::fs::File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut buf))
        .map_err(|e| ConsoleError::new("internal").detail(format!("/dev/urandom: {}", e)))?;
    Ok(buf)
}

pub fn hex(n: usize) -> Result<String, ConsoleError> {
    Ok(to_hex(&bytes(n)?))
}

pub fn url_safe(n: usize) -> Result<String, ConsoleError> {
    Ok(URL_SAFE_NO_PAD.encode(bytes(n)?))
}

pub fn to_hex(b: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(b.len() * 2);
    for byte in b {
        s.push(DIGITS[(byte >> 4) as usize] as char);
        s.push(DIGITS[(byte & 0x0f) as usize] as char);
    }
    s
}

/// SHA-256 of `text`, as lower-case hex: how API keys and operator tokens are stored.
pub fn sha256_hex(text: &str) -> String {
    use sha2::{Digest, Sha256};
    to_hex(&Sha256::digest(text.as_bytes()))
}

/// Equal strings, compared in time that does not depend on where they differ.
pub fn constant_time_eq(a: &str, b: &str) -> bool {
    let (a, b) = (a.as_bytes(), b.as_bytes());
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hex_encoding() {
        assert_eq!(to_hex(&[0x00, 0x0f, 0xa5, 0xff]), "000fa5ff");
        assert_eq!(hex(16).unwrap().len(), 32);
        assert_ne!(hex(16).unwrap(), hex(16).unwrap());
    }

    #[test]
    fn sha256_of_a_known_value() {
        assert_eq!(sha256_hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }

    #[test]
    fn constant_time_comparison() {
        assert!(constant_time_eq("abc", "abc"));
        assert!(!constant_time_eq("abc", "abd"));
        assert!(!constant_time_eq("abc", "abcd"));
        assert!(constant_time_eq("", ""));
    }

    #[test]
    fn url_safe_has_no_padding() {
        let s = url_safe(10).unwrap();
        assert!(!s.contains('='));
        assert!(s.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_'));
    }
}
