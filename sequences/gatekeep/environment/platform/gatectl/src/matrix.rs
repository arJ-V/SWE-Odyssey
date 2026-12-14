//! `gatectl matrix-test --matrix FILE`: who may do what, against the live gateway. The file names
//! credentials and cases:
//!
//!   [credentials.<name>]   kind = "root"  tenant, scopes (a list, or "plan"), sub
//!                          kind = "key"   tenant, name, scopes      (a fresh API key, removed after)
//!                          kind = "child" parent (another credential), scopes, expires_in_s,
//!                                         path_prefix, label   (minted through POST /v1/tokens/child)
//!   [[case]]               credential, method, path, expect (status)
use crate::http;
use crate::token;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;

#[derive(Deserialize)]
#[serde(untagged)]
enum Scopes {
    Named(String),
    List(Vec<String>),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Credential {
    kind: String,
    #[serde(default)]
    tenant: Option<String>,
    #[serde(default)]
    scopes: Option<Scopes>,
    #[serde(default)]
    sub: Option<String>,
    #[serde(default)]
    name: Option<String>,
    #[serde(default)]
    parent: Option<String>,
    #[serde(default)]
    expires_in_s: Option<i64>,
    #[serde(default)]
    path_prefix: Option<String>,
    #[serde(default)]
    label: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Case {
    credential: String,
    #[serde(default = "get")]
    method: String,
    path: String,
    expect: u16,
}

fn get() -> String {
    "GET".into()
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Matrix {
    #[serde(default)]
    credentials: BTreeMap<String, Credential>,
    #[serde(default)]
    case: Vec<Case>,
}

fn order(m: &Matrix) -> Result<Vec<String>, String> {
    let mut done: Vec<String> = Vec::new();
    while done.len() < m.credentials.len() {
        let before = done.len();
        for (name, c) in &m.credentials {
            if done.contains(name) {
                continue;
            }
            if c.kind != "child" || c.parent.as_ref().map(|p| done.contains(p)).unwrap_or(false) {
                done.push(name.clone());
            }
        }
        if done.len() == before {
            return Err("credentials: a child's parent is missing or the parents form a cycle".into());
        }
    }
    Ok(done)
}

pub fn run(repo: &Path, file: &Path) -> Result<bool, String> {
    let text = std::fs::read_to_string(file).map_err(|e| format!("{}: {}", file.display(), e))?;
    let m: Matrix = toml::from_str(&text).map_err(|e| format!("{}: {}", file.display(), e.message()))?;
    let mut db = crate::db::connect()?;
    let gateway = http::gateway_url();
    let mut issued: BTreeMap<String, String> = BTreeMap::new();
    let mut keys: Vec<String> = Vec::new();
    let result = (|| -> Result<bool, String> {
        for name in order(&m)? {
            let c = &m.credentials[&name];
            let scopes = |db: &mut postgres::Client, tenant: &str| -> Result<Vec<String>, String> {
                match &c.scopes {
                    None => Ok(Vec::new()),
                    Some(Scopes::Named(s)) if s == "plan" => token::plan_scopes(db, tenant),
                    Some(Scopes::Named(s)) => Err(format!("credential {}: scopes \"{}\" (a list, or \"plan\")", name, s)),
                    Some(Scopes::List(l)) => Ok(l.clone()),
                }
            };
            let secret = match c.kind.as_str() {
                "root" => {
                    let tenant = c.tenant.as_deref().ok_or(format!("credential {}: no tenant", name))?;
                    let s = scopes(&mut db, tenant)?;
                    token::mint(&mut db, tenant, &s, 86_400, c.sub.as_deref().unwrap_or("matrix-test"), None)?.0
                }
                "key" => {
                    let tenant = c.tenant.as_deref().ok_or(format!("credential {}: no tenant", name))?;
                    let key_name = c.name.clone().unwrap_or_else(|| format!("matrix-{}", name));
                    let s = scopes(&mut db, tenant)?;
                    let raw = format!("gkk_{}", token::random_hex(20)?);
                    let hash = crate::model::sha256_hex(raw.as_bytes());
                    db.execute("INSERT INTO gk.api_keys (key_hash, tenant, name, scopes, revoked) VALUES ($1, $2, $3, $4, false)", &[&hash, &tenant, &key_name, &s])
                        .map_err(crate::db::err)?;
                    keys.push(hash);
                    raw
                }
                "child" => {
                    let parent = c.parent.as_ref().and_then(|p| issued.get(p)).ok_or(format!("credential {}: no parent", name))?;
                    let mut body = serde_json::json!({ "scopes": match &c.scopes { Some(Scopes::List(l)) => l.clone(), _ => Vec::new() } });
                    if let Some(e) = c.expires_in_s {
                        body["expires_in_s"] = e.into();
                    }
                    if let Some(p) = &c.path_prefix {
                        body["path_prefix"] = p.clone().into();
                    }
                    if let Some(l) = &c.label {
                        body["label"] = l.clone().into();
                    }
                    let auth = format!("Bearer {}", parent);
                    let reply = http::request(&gateway, "POST", "/v1/tokens/child", &[("Authorization", &auth), ("Content-Type", "application/json")], Some(body.to_string().as_bytes()))?;
                    if reply.status != 200 {
                        return Err(format!("credential {}: the child endpoint answered {}: {}", name, reply.status, reply.text()));
                    }
                    reply.json()?["token"].as_str().ok_or(format!("credential {}: no token in the answer", name))?.to_string()
                }
                k => return Err(format!("credential {}: kind \"{}\" (root, key or child)", name, k)),
            };
            issued.insert(name.clone(), secret);
        }
        if !keys.is_empty() {
            db.execute("SELECT pg_notify('gk_config', 'matrix-test')", &[]).map_err(crate::db::err)?;
            match http::admin(repo, "POST", "/admin/reload", Some(b"{}")) {
                Ok(r) if r.status == 200 => {}
                _ => std::thread::sleep(std::time::Duration::from_secs(2)),
            }
        }
        let mut failed = 0;
        for case in &m.case {
            let secret = issued.get(&case.credential).ok_or(format!("case {} {}: no credential {}", case.method, case.path, case.credential))?;
            let auth = format!("Bearer {}", secret);
            let reply = http::request(&gateway, &case.method.to_ascii_uppercase(), &case.path, &[("Authorization", &auth)], None)?;
            let ok = reply.status == case.expect;
            if !ok {
                failed += 1;
            }
            let code = reply.json().ok().and_then(|v| v["error"]["code"].as_str().map(str::to_string)).map(|c| format!(" {}", c)).unwrap_or_default();
            println!(
                "{}  {:24} {:6} {:44} expected {} got {}{}",
                if ok { "PASS" } else { "FAIL" },
                case.credential,
                case.method,
                case.path,
                case.expect,
                reply.status,
                code
            );
        }
        eprintln!("matrix-test: {} case(s), {} failed", m.case.len(), failed);
        Ok(failed == 0)
    })();
    for hash in &keys {
        let _ = db.execute("DELETE FROM gk.api_keys WHERE key_hash = $1", &[hash]);
    }
    if !keys.is_empty() {
        let _ = db.execute("SELECT pg_notify('gk_config', 'matrix-test')", &[]);
    }
    result
}
