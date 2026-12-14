//! Root tokens: `gk1.<base64url(claims)>.<base64url(HMAC-SHA256)>` over `gk1.` and the claims'
//! text, keyed by the tenant's active key (ADR 0002). `token mint` records each in gk.tokens.
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use hmac::{Hmac, Mac};
use postgres::Client;
use serde_json::json;
use sha2::Sha256;

pub fn random_hex(bytes: usize) -> Result<String, String> {
    use std::io::Read;
    let mut buf = vec![0u8; bytes];
    std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut buf)).map_err(|e| format!("/dev/urandom: {}", e))?;
    Ok(buf.iter().map(|b| format!("{:02x}", b)).collect())
}

/// Business time now, in Unix seconds: the running gateway's clock if it answers, else the manual
/// clock's start under GK_CLOCK=manual, else the system clock.
pub fn business_now() -> i64 {
    if let Ok(repo) = crate::find_repo(None) {
        if let Ok(reply) = crate::http::admin(&repo, "GET", "/admin/clock", None) {
            if let Some(t) = reply.json().ok().and_then(|v| v.get("now").and_then(|n| n.as_str()).map(str::to_string)) {
                if let Some(s) = parse_rfc3339(&t) {
                    return s;
                }
            }
        }
    }
    if std::env::var("GK_CLOCK").map(|v| v == "manual").unwrap_or(false) {
        let start = std::env::var("GK_CLOCK_START").unwrap_or_else(|_| "2026-03-02T09:00:00Z".into());
        if let Some(s) = parse_rfc3339(&start) {
            return s;
        }
    }
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

pub fn parse_rfc3339(s: &str) -> Option<i64> {
    let b = s.as_bytes();
    if b.len() < 20 || b[4] != b'-' || b[7] != b'-' || b[10] != b'T' {
        return None;
    }
    let num = |r: std::ops::Range<usize>| s.get(r).and_then(|x| x.parse::<i64>().ok());
    let (y, m, d, h, mi, se) = (num(0..4)?, num(5..7)?, num(8..10)?, num(11..13)?, num(14..16)?, num(17..19)?);
    let y2 = if m <= 2 { y - 1 } else { y };
    let era = if y2 >= 0 { y2 } else { y2 - 399 } / 400;
    let yoe = y2 - era * 400;
    let doy = (153 * ((m + 9) % 12) + 2) / 5 + d - 1;
    let days = era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468;
    Some(days * 86_400 + h * 3600 + mi * 60 + se)
}

pub fn sign(key: &[u8], claims: &serde_json::Value) -> Result<String, String> {
    let body = URL_SAFE_NO_PAD.encode(claims.to_string());
    let mut mac = Hmac::<Sha256>::new_from_slice(key).map_err(|e| e.to_string())?;
    mac.update(b"gk1.");
    mac.update(body.as_bytes());
    Ok(format!("gk1.{}.{}", body, URL_SAFE_NO_PAD.encode(mac.finalize().into_bytes())))
}

pub fn plan_scopes(db: &mut Client, tenant: &str) -> Result<Vec<String>, String> {
    let rows = db
        .query("SELECT ps.scope FROM gk.tenants t JOIN gk.plan_scopes ps ON ps.plan = t.plan WHERE t.id = $1 ORDER BY ps.scope", &[&tenant])
        .map_err(crate::db::err)?;
    Ok(rows.iter().map(|r| r.get(0)).collect())
}

/// Mint and record a root token; returns (token, jti).
pub fn mint(db: &mut Client, tenant: &str, scopes: &[String], ttl: i64, sub: &str, prefix: Option<&str>) -> Result<(String, String), String> {
    let row = db
        .query_opt("SELECT secret FROM gk.token_keys WHERE tenant = $1 AND active", &[&tenant])
        .map_err(crate::db::err)?
        .ok_or_else(|| format!("tenant {} has no active token key", tenant))?;
    let key: Vec<u8> = row.get(0);
    let jti = format!("t-{}", random_hex(12)?);
    let now = business_now();
    let exp = now + ttl;
    let mut claims = json!({ "jti": jti, "ten": tenant, "sub": sub, "scp": scopes, "exp": exp });
    if let Some(p) = prefix {
        claims["pfx"] = json!(p);
    }
    let token = sign(&key, &claims)?;
    db.execute(
        "INSERT INTO gk.tokens (jti, tenant, sub, scopes, issued_at, exp, revoked) VALUES ($1, $2, $3, $4, $5, $6, false)",
        &[&jti, &tenant, &sub, &scopes, &now, &exp],
    )
    .map_err(crate::db::err)?;
    Ok((token, jti))
}

pub fn mint_cmd(tenant: &str, scopes: &str, ttl: i64, sub: &str, prefix: Option<&str>) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let scopes: Vec<String> = if scopes == "plan" {
        plan_scopes(&mut db, tenant)?
    } else {
        scopes.split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect()
    };
    let (token, _) = mint(&mut db, tenant, &scopes, ttl, sub, prefix)?;
    println!("{}", token);
    Ok(true)
}

pub fn inspect(token: &str) -> Result<bool, String> {
    let mut parts = token.split('.');
    let (Some(kind), Some(body)) = (parts.next(), parts.next()) else {
        return Err("not a gk1 token".into());
    };
    if kind != "gk1" {
        return Err("not a gk1 token".into());
    }
    let raw = URL_SAFE_NO_PAD.decode(body.split('~').next().unwrap_or(body)).map_err(|e| e.to_string())?;
    let claims: serde_json::Value = serde_json::from_slice(&raw).map_err(|e| e.to_string())?;
    println!("{}", serde_json::to_string_pretty(&claims).map_err(|e| e.to_string())?);
    Ok(true)
}
