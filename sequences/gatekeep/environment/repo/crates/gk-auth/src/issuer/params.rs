//! The token endpoint's request parameters (ADR 0014). RFC 6749 sends them as an
//! `application/x-www-form-urlencoded` body (section 4.4.2, appendix B); clients that cannot send a
//! form may send a JSON object whose values are strings (or, for `expires_in`, a whole number).
//!
//! Two rules of RFC 6749 section 3.2 apply to both: a parameter sent without a value is treated as
//! if it had not been sent, and a parameter sent more than once is refused. Parameters the endpoint
//! does not know are ignored (section 3.2: "MUST ignore unrecognized request parameters").
use serde_json::Value;

/// How the body was sent (its `Content-Type`, parameters such as `charset` ignored).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Media {
    Form,
    Json,
}

impl Media {
    /// The media type of a `Content-Type` value, if it is one the endpoint reads.
    pub fn of(content_type: &str) -> Option<Media> {
        let essence = content_type.split(';').next().unwrap_or("").trim().to_ascii_lowercase();
        match essence.as_str() {
            "application/x-www-form-urlencoded" => Some(Media::Form),
            "application/json" => Some(Media::Json),
            _ => None,
        }
    }
}

/// The parameters, in the order sent, each name at most once, none with an empty value.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Params {
    pairs: Vec<(String, String)>,
}

impl Params {
    pub fn parse(media: Media, body: &[u8]) -> Result<Params, String> {
        match media {
            Media::Form => Params::from_form(body),
            Media::Json => Params::from_json(body),
        }
    }

    /// `name=value&name=value`, `+` for a space and `%XX` for any byte; the decoded text must be
    /// UTF-8.
    pub fn from_form(body: &[u8]) -> Result<Params, String> {
        let mut p = Params::default();
        for part in body.split(|b| *b == b'&').filter(|part| !part.is_empty()) {
            let (name, value) = match part.iter().position(|b| *b == b'=') {
                Some(i) => (&part[..i], &part[i + 1..]),
                None => (part, &b""[..]),
            };
            p.add(decode(name)?, decode(value)?)?;
        }
        Ok(p)
    }

    /// A JSON object of strings. `expires_in` may also be a whole number; `null` counts as not
    /// sent. Anything nested is refused, so a parameter has exactly one reading.
    pub fn from_json(body: &[u8]) -> Result<Params, String> {
        let value: Value = serde_json::from_slice(body).map_err(|e| format!("body is not JSON: {}", e))?;
        let Value::Object(map) = value else {
            return Err("body is not a JSON object".into());
        };
        let mut p = Params::default();
        for (name, v) in map {
            let text = match v {
                Value::String(s) => s,
                Value::Null => continue,
                Value::Number(n) if name == "expires_in" && n.is_i64() => n.to_string(),
                _ => return Err(format!("parameter {} must be a string", name)),
            };
            p.add(name, text)?;
        }
        Ok(p)
    }

    fn add(&mut self, name: String, value: String) -> Result<(), String> {
        if name.is_empty() {
            return Err("a parameter has no name".into());
        }
        if self.pairs.iter().any(|(n, _)| *n == name) {
            return Err(format!("parameter {} is sent more than once", name));
        }
        if !value.is_empty() {
            self.pairs.push((name, value));
        }
        Ok(())
    }

    pub fn get(&self, name: &str) -> Option<&str> {
        self.pairs.iter().find(|(n, _)| n == name).map(|(_, v)| v.as_str())
    }

    pub fn names(&self) -> impl Iterator<Item = &str> {
        self.pairs.iter().map(|(n, _)| n.as_str())
    }

    pub fn is_empty(&self) -> bool {
        self.pairs.is_empty()
    }
}

fn hex(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

/// One form component, decoded.
pub fn decode(raw: &[u8]) -> Result<String, String> {
    let mut out = Vec::with_capacity(raw.len());
    let mut i = 0;
    while i < raw.len() {
        match raw[i] {
            b'+' => out.push(b' '),
            b'%' => {
                let byte = raw.get(i + 1).copied().and_then(hex).zip(raw.get(i + 2).copied().and_then(hex));
                let Some((hi, lo)) = byte else {
                    return Err("a % in the body is not followed by two hex digits".into());
                };
                out.push(hi * 16 + lo);
                i += 2;
            }
            b => out.push(b),
        }
        i += 1;
    }
    String::from_utf8(out).map_err(|_| "the body does not decode to UTF-8".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn form(body: &str) -> Result<Params, String> {
        Params::from_form(body.as_bytes())
    }

    #[test]
    fn media_types_ignore_parameters_and_case() {
        assert_eq!(Media::of("application/x-www-form-urlencoded"), Some(Media::Form));
        assert_eq!(Media::of("Application/X-WWW-Form-URLEncoded; charset=UTF-8"), Some(Media::Form));
        assert_eq!(Media::of("application/json;charset=utf-8"), Some(Media::Json));
        assert_eq!(Media::of("text/plain"), None);
        assert_eq!(Media::of(""), None);
    }

    #[test]
    fn a_form_decodes_plus_and_percent() {
        let p = form("grant_type=client_credentials&scope=orders%3Aread+invoices%3Aread").unwrap_or_default();
        assert_eq!(p.get("grant_type"), Some("client_credentials"));
        assert_eq!(p.get("scope"), Some("orders:read invoices:read"));
        assert_eq!(p.names().collect::<Vec<_>>(), vec!["grant_type", "scope"]);
    }

    #[test]
    fn empty_values_count_as_not_sent() {
        let p = form("grant_type=client_credentials&scope=&expires_in").unwrap_or_default();
        assert_eq!(p.get("scope"), None);
        assert_eq!(p.get("expires_in"), None);
        assert!(form("").map(|p| p.is_empty()).unwrap_or(false));
        assert!(form("&&").map(|p| p.is_empty()).unwrap_or(false));
    }

    #[test]
    fn a_parameter_sent_twice_is_refused() {
        assert!(form("scope=a&scope=b").is_err());
        assert!(form("scope=a&scope=").is_err(), "even when the second is empty");
        assert!(form("=x").is_err());
    }

    #[test]
    fn bad_escapes_are_refused() {
        assert!(form("scope=%4").is_err());
        assert!(form("scope=%zz").is_err());
        assert!(form("scope=%ff%fe").is_err(), "not UTF-8");
        assert_eq!(decode(b"caf%C3%A9").ok(), Some("caf\u{e9}".to_string()));
        assert_eq!(decode(b"a%2Bb").ok(), Some("a+b".to_string()));
    }

    #[test]
    fn json_takes_strings_and_a_numeric_lifetime() {
        let p = Params::from_json(br#"{"grant_type": "client_credentials", "expires_in": 600, "scope": null}"#).unwrap_or_default();
        assert_eq!(p.get("grant_type"), Some("client_credentials"));
        assert_eq!(p.get("expires_in"), Some("600"));
        assert_eq!(p.get("scope"), None);
    }

    #[test]
    fn json_refuses_what_has_two_readings() {
        assert!(Params::from_json(br#"{"scope": ["orders:read"]}"#).is_err());
        assert!(Params::from_json(br#"{"grant_type": 1}"#).is_err());
        assert!(Params::from_json(br#"{"expires_in": 60.5}"#).is_err());
        assert!(Params::from_json(br#"["grant_type"]"#).is_err());
        assert!(Params::from_json(b"grant_type=client_credentials").is_err());
    }

    #[test]
    fn parse_dispatches_on_the_media_type() {
        assert_eq!(Params::parse(Media::Form, b"a=1").map(|p| p.get("a").map(str::to_string)), Ok(Some("1".into())));
        assert_eq!(Params::parse(Media::Json, br#"{"a":"1"}"#).map(|p| p.get("a").map(str::to_string)), Ok(Some("1".into())));
    }
}
