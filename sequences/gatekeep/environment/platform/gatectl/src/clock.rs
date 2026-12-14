//! The running gateway's admin listener (`reload`, `clock`) and the audit trail (`audit tail`).
use std::path::Path;

fn check(reply: crate::http::Reply) -> Result<serde_json::Value, String> {
    if reply.status != 200 {
        return Err(format!("the gateway answered {}: {}", reply.status, reply.text()));
    }
    reply.json()
}

pub fn reload(repo: &Path) -> Result<bool, String> {
    let v = check(crate::http::admin(repo, "POST", "/admin/reload", Some(b"{}"))?)?;
    println!("snapshot generation {}", v["generation"]);
    Ok(true)
}

pub fn show(repo: &Path) -> Result<bool, String> {
    let v = check(crate::http::admin(repo, "GET", "/admin/clock", None)?)?;
    println!("{} ({})", v["now"].as_str().unwrap_or("?"), if v["manual"].as_bool().unwrap_or(false) { "manual" } else { "system clock" });
    Ok(true)
}

pub fn advance(repo: &Path, duration: &str) -> Result<bool, String> {
    let body = serde_json::json!({ "advance": duration }).to_string();
    let v = check(crate::http::admin(repo, "POST", "/admin/clock", Some(body.as_bytes()))?)?;
    println!("{}", v["now"].as_str().unwrap_or("?"));
    Ok(true)
}

pub fn audit_tail(tenant: Option<&str>, n: i64) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let rows = db
        .query(
            "SELECT to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), coalesce(tenant, '-'), kind, coalesce(correlation_id, '-'), \
             coalesce(detail, ''), coalesce(internal, ''), coalesce(fields::text, '{}') \
             FROM audit.events WHERE ($1::text IS NULL OR tenant = $1) ORDER BY at DESC, id DESC LIMIT $2",
            &[&tenant, &n],
        )
        .map_err(crate::db::err)?;
    for r in rows.iter().rev() {
        let cols: Vec<String> = (0..7).map(|i| r.get::<_, String>(i)).collect();
        println!("{} {} {} {}\n    detail: {}\n    internal: {}\n    fields: {}", cols[0], cols[1], cols[2], cols[3], cols[4], cols[5], cols[6]);
    }
    Ok(true)
}
