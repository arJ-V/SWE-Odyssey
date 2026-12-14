//! The partner SDKs' shared vectors (sdk/vectors/, ADR 0015 "Partner SDKs"), from the gateway's
//! side: the tokens are what `token::sign` writes, the gateway refuses what the vectors say it
//! refuses, and the child requests are bodies the child endpoint reads. The SDKs check the same
//! files in Python and TypeScript (sdk/test.sh), so the three cannot drift apart unnoticed.
use gk_auth::child::ChildRequest;
use gk_auth::token::{self, Claims};
use gk_core::config::ConfigRows;
use gk_core::snapshot::Snapshot;
use serde_json::Value;
use std::path::PathBuf;

fn vectors(file: &str) -> Value {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../sdk/vectors").join(file);
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e));
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("{}: {}", path.display(), e))
}

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
}

fn str_of<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().unwrap_or_else(|| panic!("{} is not a string in {}", key, v))
}

/// A snapshot in which every tenant of the vectors verifies with the vectors' key.
fn snapshot(key: &[u8], tenants: &[&str]) -> Snapshot {
    let mut rows = ConfigRows::default();
    for t in tenants {
        rows.token_keys.insert(t.to_string(), key.to_vec());
        rows.verify_keys.insert(t.to_string(), vec![key.to_vec()]);
    }
    Snapshot::from_rows(1, rows)
}

#[test]
fn tokens_are_what_the_gateway_signs() {
    let v = vectors("roots.json");
    let key = unhex(str_of(&v, "key_hex"));
    let tokens = v["tokens"].as_array().unwrap();
    assert!(tokens.len() >= 4);
    for t in tokens {
        let name = str_of(t, "name");
        let claims: Claims = serde_json::from_value(t["claims"].clone()).unwrap_or_else(|e| panic!("{}: claims: {}", name, e));
        let signed = token::sign(&key, &claims).unwrap();
        assert_eq!(signed, str_of(t, "token"), "{}: token::sign writes another token", name);
        let sig = signed.rsplit('.').next().unwrap();
        use base64::Engine;
        let raw = base64::engine::general_purpose::URL_SAFE_NO_PAD.decode(sig).unwrap();
        assert_eq!(raw, unhex(str_of(t, "signature_hex")), "{}: signature_hex", name);
    }
}

#[test]
fn the_inspection_is_the_claims() {
    let v = vectors("roots.json");
    for t in v["tokens"].as_array().unwrap() {
        let (c, i) = (&t["claims"], &t["inspect"]);
        let name = str_of(t, "name");
        assert_eq!(i["tenant"], c["ten"], "{}", name);
        assert_eq!(i["jti"], c["jti"], "{}", name);
        assert_eq!(i["sub"], c["sub"], "{}", name);
        assert_eq!(i["scopes"], c["scp"], "{}", name);
        assert_eq!(i["exp"], c["exp"], "{}", name);
        assert_eq!(i["prefix"], c.get("pfx").cloned().unwrap_or(Value::Null), "{}", name);
        assert_eq!(i["parent"], c.get("par").cloned().unwrap_or(Value::Null), "{}", name);
        let kind = if c.get("par").is_some() { "child" } else { "root" };
        assert_eq!(i["kind"], kind, "{}", name);
    }
}

#[test]
fn the_gateway_accepts_and_refuses_what_the_vectors_say() {
    let v = vectors("roots.json");
    let key = unhex(str_of(&v, "key_hex"));
    let snap = snapshot(&key, &["t-devco", "t-devlab"]);
    for t in v["tokens"].as_array().unwrap() {
        let name = str_of(t, "name");
        if t["inspect"]["parent"].is_string() {
            // A child is checked by the child endpoint's rules (ADR 0002), not by its format.
            continue;
        }
        let got = match token::verify(&snap, str_of(t, "token")) {
            Ok(_) => Value::Null,
            Err(e) => Value::String(e.code.to_string()),
        };
        assert_eq!(got, t["verify"], "{}", name);
    }
    let m = vectors("malformed.json");
    for case in m["cases"].as_array().unwrap() {
        let name = str_of(case, "name");
        let got = token::verify(&snap, str_of(case, "token")).map(|_| ()).map_err(|e| e.code);
        assert_eq!(got, Err(str_of(case, "verify_error")), "{}", name);
    }
}

#[test]
fn child_requests_are_bodies_the_endpoint_reads() {
    const FIELDS: [&str; 4] = ["scopes", "expires_in_s", "path_prefix", "label"];
    let v = vectors("children.json");
    for c in v["children"].as_array().unwrap() {
        let name = str_of(c, "name");
        let body = c["request"].as_object().unwrap();
        for k in body.keys() {
            assert!(FIELDS.contains(&k.as_str()), "{}: the endpoint has no field {}", name, k);
        }
        let req: ChildRequest = serde_json::from_value(c["request"].clone()).unwrap_or_else(|e| panic!("{}: {}", name, e));
        let caveat = &c["caveat"];
        if let Some(scopes) = caveat.get("scopes") {
            assert_eq!(&serde_json::to_value(&req.scopes).unwrap(), scopes, "{}", name);
        }
        if let Some(prefix) = caveat.get("prefix") {
            assert_eq!(req.path_prefix.as_deref(), prefix.as_str(), "{}", name);
        }
        assert_eq!(req.label.as_deref(), caveat.get("label").and_then(Value::as_str), "{}", name);
    }
}

#[test]
fn every_child_names_a_parent_of_the_token_vectors() {
    let tokens = vectors("roots.json");
    let names: Vec<&str> = tokens["tokens"].as_array().unwrap().iter().map(|t| str_of(t, "name")).collect();
    let v = vectors("children.json");
    for c in v["children"].as_array().unwrap().iter().chain(v["refused"].as_array().unwrap()) {
        match c["parent"].as_str() {
            Some(p) => assert!(names.contains(&p), "{}: no token vector {}", str_of(c, "name"), p),
            None => assert_eq!(c["error"], "token_invalid", "{}", str_of(c, "name")),
        }
    }
}

/// The SDKs' own suites, in Python and TypeScript (slow: compiles with tsc). Run with
/// `cargo test -p gk-auth --test sdk_vectors -- --ignored` or `sdk/test.sh`.
#[test]
#[ignore]
fn the_sdk_suites_pass() {
    let script = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../sdk/test.sh");
    let out = std::process::Command::new("bash").arg(&script).arg("sdks").output().unwrap();
    let text = format!("{}{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    assert!(out.status.success(), "sdk/test.sh sdks failed:\n{}", text);
}
