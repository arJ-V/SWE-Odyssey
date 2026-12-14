//! The console (ADR 0011): tenants, their settings and their credentials, in the database the PG*
//! settings name. Every write ends with `NOTIFY gk_config`, so a running gateway rebuilds its
//! snapshot.
use crate::token::{business_now, random_hex};
use postgres::Client;

pub fn fmt_time(secs: i64) -> String {
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", y, m, d, rem / 3600, (rem / 60) % 60, rem % 60)
}

fn who() -> String {
    std::env::var("GK_CONSOLE_USER").or_else(|_| std::env::var("PGUSER")).unwrap_or_else(|_| "console".into())
}

fn notify(db: &mut Client, what: &str) -> Result<(), String> {
    db.execute("SELECT pg_notify('gk_config', $1)", &[&what]).map_err(crate::db::err)?;
    Ok(())
}

fn has_table(db: &mut Client, name: &str) -> Result<bool, String> {
    let row = db.query_one("SELECT to_regclass($1) IS NOT NULL", &[&name]).map_err(crate::db::err)?;
    Ok(row.get(0))
}

// --- tenants -------------------------------------------------------------------------------------

pub fn tenants_list(plan: Option<&str>) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let rows = db
        .query(
            "SELECT t.id, t.name, t.plan, \
               (SELECT count(*) FROM gk.tokens k WHERE k.tenant = t.id AND NOT k.revoked), \
               (SELECT count(*) FROM gk.api_keys a WHERE a.tenant = t.id AND NOT a.revoked), \
               (SELECT count(*) FROM gk.tenant_settings s WHERE s.tenant = t.id) \
             FROM gk.tenants t WHERE ($1::text IS NULL OR t.plan = $1) ORDER BY t.id",
            &[&plan],
        )
        .map_err(crate::db::err)?;
    println!("{:16} {:12} {:>7} {:>5} {:>9}  name", "tenant", "plan", "tokens", "keys", "settings");
    for r in &rows {
        let (id, name, plan, tokens, keys, settings): (String, String, String, i64, i64, i64) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5));
        println!("{:16} {:12} {:>7} {:>5} {:>9}  {}", id, plan, tokens, keys, settings, name);
    }
    eprintln!("{} tenant(s)", rows.len());
    Ok(true)
}

pub fn tenants_show(id: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let Some(t) = db.query_opt("SELECT name, plan FROM gk.tenants WHERE id = $1", &[&id]).map_err(crate::db::err)? else {
        return Err(format!("no tenant {}", id));
    };
    let (name, plan): (String, String) = (t.get(0), t.get(1));
    println!("{}  {}\nplan        {}", id, name, plan);
    let scopes: Vec<String> = db
        .query("SELECT scope FROM gk.plan_scopes WHERE plan = $1 ORDER BY scope", &[&plan])
        .map_err(crate::db::err)?
        .iter()
        .map(|r| r.get(0))
        .collect();
    println!("plan scopes {}", scopes.join(", "));
    println!("token keys");
    for r in db.query("SELECT kid, active, retired FROM gk.token_keys WHERE tenant = $1 ORDER BY kid", &[&id]).map_err(crate::db::err)? {
        let (kid, active, retired): (String, bool, bool) = (r.get(0), r.get(1), r.get(2));
        println!("  {:10} {}", kid, if active { "active" } else if retired { "retired" } else { "verify-only" });
    }
    let tokens = db
        .query("SELECT count(*) FILTER (WHERE NOT revoked), count(*) FILTER (WHERE revoked) FROM gk.tokens WHERE tenant = $1", &[&id])
        .map_err(crate::db::err)?;
    let (live, revoked): (i64, i64) = (tokens[0].get(0), tokens[0].get(1));
    println!("root tokens {} ({} revoked); `gatectl credentials list --tenant {}`", live, revoked, id);
    println!("api keys");
    for r in db.query("SELECT name, scopes, revoked FROM gk.api_keys WHERE tenant = $1 ORDER BY name, revoked", &[&id]).map_err(crate::db::err)? {
        let (kname, kscopes, krevoked): (String, Vec<String>, bool) = (r.get(0), r.get(1), r.get(2));
        println!("  {:20} {}{}", kname, kscopes.join(","), if krevoked { "  (revoked)" } else { "" });
    }
    if has_table(&mut db, "gk.legacy_basic_users")? {
        let rows = db.query("SELECT login, contact FROM gk.legacy_basic_users WHERE tenant = $1 ORDER BY login", &[&id]).map_err(crate::db::err)?;
        if !rows.is_empty() {
            println!("basic logins");
            for r in rows {
                let (login, contact): (String, String) = (r.get(0), r.get(1));
                println!("  {:20} {}", login, contact);
            }
        }
    }
    println!("settings");
    for r in db
        .query("SELECT key, value, updated_at, updated_by FROM gk.tenant_settings WHERE tenant = $1 ORDER BY key", &[&id])
        .map_err(crate::db::err)?
    {
        let (k, v, at, by): (String, String, i64, String) = (r.get(0), r.get(1), r.get(2), r.get(3));
        println!("  {:36} {:24} ({} by {})", k, v, fmt_time(at), by);
    }
    Ok(true)
}

// --- settings ------------------------------------------------------------------------------------

pub fn settings_list(tenant: Option<&str>, prefix: Option<&str>) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let like = prefix.map(|p| format!("{}%", p.replace('%', "\\%").replace('_', "\\_")));
    let rows = db
        .query(
            "SELECT tenant, key, value, updated_at, updated_by FROM gk.tenant_settings \
             WHERE ($1::text IS NULL OR tenant = $1) AND ($2::text IS NULL OR key LIKE $2) ORDER BY tenant, key",
            &[&tenant, &like],
        )
        .map_err(crate::db::err)?;
    for r in &rows {
        let (t, k, v, at, by): (String, String, String, i64, String) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4));
        println!("{:16} {:36} {:24} {} {}", t, k, v, fmt_time(at), by);
    }
    eprintln!("{} setting(s)", rows.len());
    Ok(true)
}

pub fn settings_get(tenant: &str, key: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    match db.query_opt("SELECT value FROM gk.tenant_settings WHERE tenant = $1 AND key = $2", &[&tenant, &key]).map_err(crate::db::err)? {
        Some(r) => {
            println!("{}", r.get::<_, String>(0));
            Ok(true)
        }
        None => Err(format!("{} has no setting {}", tenant, key)),
    }
}

pub fn settings_set(tenant: &str, key: &str, value: &str) -> Result<bool, String> {
    let word = |s: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
    if !key.split('.').all(word) || !key.contains('.') {
        return Err(format!("setting keys are dotted lower-case words (billing.invoice_day), not {}", key));
    }
    let mut db = crate::db::connect()?;
    if db.query_opt("SELECT 1 FROM gk.tenants WHERE id = $1", &[&tenant]).map_err(crate::db::err)?.is_none() {
        return Err(format!("no tenant {}", tenant));
    }
    db.execute(
        "INSERT INTO gk.tenant_settings (tenant, key, value, updated_at, updated_by) VALUES ($1, $2, $3, $4, $5) \
         ON CONFLICT (tenant, key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at, updated_by = EXCLUDED.updated_by",
        &[&tenant, &key, &value, &business_now(), &who()],
    )
    .map_err(crate::db::err)?;
    notify(&mut db, "settings")?;
    println!("{} {} = {}", tenant, key, value);
    Ok(true)
}

pub fn settings_unset(tenant: &str, key: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let n = db.execute("DELETE FROM gk.tenant_settings WHERE tenant = $1 AND key = $2", &[&tenant, &key]).map_err(crate::db::err)?;
    notify(&mut db, "settings")?;
    println!("{} setting(s) removed", n);
    Ok(true)
}

// --- credentials ---------------------------------------------------------------------------------

pub fn credentials_list(tenant: &str, kind: Option<&str>, all: bool, sub: Option<&str>) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let want = |k: &str| kind.map(|x| x == k).unwrap_or(true);
    let like = sub.map(|s| format!("{}%", s));
    if want("token") {
        let rows = db
            .query(
                "SELECT jti, sub, scopes, issued_at, exp, revoked FROM gk.tokens WHERE tenant = $1 AND ($2 OR NOT revoked) \
                 AND ($3::text IS NULL OR sub LIKE $3) ORDER BY issued_at, jti",
                &[&tenant, &all, &like],
            )
            .map_err(crate::db::err)?;
        println!("root tokens ({})", rows.len());
        for r in rows {
            let (jti, s, scopes, issued, exp, revoked): (String, String, Vec<String>, i64, i64, bool) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5));
            println!(
                "  {:24} {:28} issued {} expires {}{}  {}",
                jti,
                s,
                &fmt_time(issued)[..10],
                &fmt_time(exp)[..10],
                if revoked { " REVOKED" } else { "" },
                scopes.join(",")
            );
        }
    }
    if want("child") && has_table(&mut db, "gk.token_children")? {
        let rows = db
            .query(
                "SELECT jti, parent_jti, scopes, coalesce(path_prefix, ''), coalesce(label, ''), exp, revoked FROM gk.token_children \
                 WHERE tenant = $1 AND ($2 OR NOT revoked) ORDER BY jti",
                &[&tenant, &all],
            )
            .map_err(crate::db::err)?;
        println!("children minted by the child endpoint ({})", rows.len());
        for r in rows {
            let (jti, parent, scopes, pfx, label, exp, revoked): (String, String, Vec<String>, String, String, i64, bool) =
                (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5), r.get(6));
            println!(
                "  {:24} parent {:24} {} prefix {} expires {}{}  {}",
                jti,
                parent,
                if label.is_empty() { "-".to_string() } else { label },
                if pfx.is_empty() { "-".to_string() } else { pfx },
                &fmt_time(exp)[..10],
                if revoked { " REVOKED" } else { "" },
                scopes.join(",")
            );
        }
    }
    if want("key") {
        let rows = db
            .query("SELECT name, scopes, revoked, left(key_hash, 12) FROM gk.api_keys WHERE tenant = $1 AND ($2 OR NOT revoked) ORDER BY name", &[&tenant, &all])
            .map_err(crate::db::err)?;
        println!("api keys ({})", rows.len());
        for r in rows {
            let (name, scopes, revoked, h): (String, Vec<String>, bool, String) = (r.get(0), r.get(1), r.get(2), r.get(3));
            println!("  key:{}/{:20} sha256 {}...{}  {}", tenant, name, h, if revoked { " REVOKED" } else { "" }, scopes.join(","));
        }
    }
    if want("basic") && has_table(&mut db, "gk.legacy_basic_users")? {
        let rows = db.query("SELECT login, scopes, contact FROM gk.legacy_basic_users WHERE tenant = $1 ORDER BY login", &[&tenant]).map_err(crate::db::err)?;
        println!("basic logins ({})", rows.len());
        for r in rows {
            let (login, scopes, contact): (String, Vec<String>, String) = (r.get(0), r.get(1), r.get(2));
            println!("  basic:{:20} {}  {}", login, scopes.join(","), contact);
        }
    }
    Ok(true)
}

pub fn credentials_show(id: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let id = id.strip_prefix("token:").unwrap_or(id);
    if let Some(r) = db
        .query_opt("SELECT tenant, sub, scopes, issued_at, exp, revoked FROM gk.tokens WHERE jti = $1", &[&id])
        .map_err(crate::db::err)?
    {
        let (tenant, s, scopes, issued, exp, revoked): (String, String, Vec<String>, i64, i64, bool) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5));
        println!("root token {}\n  tenant   {}\n  sub      {}\n  scopes   {}\n  issued   {}\n  expires  {}\n  revoked  {}", id, tenant, s, scopes.join(", "), fmt_time(issued), fmt_time(exp), revoked);
        if has_table(&mut db, "gk.token_children")? {
            let n: i64 = db.query_one("SELECT count(*) FROM gk.token_children WHERE parent_jti = $1", &[&id]).map_err(crate::db::err)?.get(0);
            println!("  children minted by the child endpoint: {}", n);
        }
        return Ok(true);
    }
    if has_table(&mut db, "gk.token_children")? {
        if let Some(r) = db
            .query_opt(
                "SELECT tenant, parent_jti, scopes, coalesce(path_prefix, ''), coalesce(label, ''), exp, revoked FROM gk.token_children WHERE jti = $1",
                &[&id],
            )
            .map_err(crate::db::err)?
        {
            let (tenant, parent, scopes, pfx, label, exp, revoked): (String, String, Vec<String>, String, String, i64, bool) =
                (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5), r.get(6));
            println!(
                "child {}\n  tenant   {}\n  parent   {}\n  label    {}\n  prefix   {}\n  scopes   {}\n  expires  {}\n  revoked  {}",
                id,
                tenant,
                parent,
                label,
                pfx,
                scopes.join(", "),
                fmt_time(exp),
                revoked
            );
            return Ok(true);
        }
    }
    let key = id.strip_prefix("key:").unwrap_or(id);
    if let Some((tenant, name)) = key.split_once('/') {
        let rows = db
            .query("SELECT scopes, revoked, left(key_hash, 12) FROM gk.api_keys WHERE tenant = $1 AND name = $2 ORDER BY revoked", &[&tenant, &name])
            .map_err(crate::db::err)?;
        if !rows.is_empty() {
            for r in rows {
                let (scopes, revoked, h): (Vec<String>, bool, String) = (r.get(0), r.get(1), r.get(2));
                println!("api key key:{}/{}\n  sha256   {}...\n  scopes   {}\n  revoked  {}", tenant, name, h, scopes.join(", "), revoked);
            }
            return Ok(true);
        }
    }
    Err(format!("no credential {} (a token jti, or <tenant>/<key name>)", id))
}

pub fn credentials_revoke(id: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let jti = id.strip_prefix("token:").unwrap_or(id);
    let mut n = db.execute("UPDATE gk.tokens SET revoked = true WHERE jti = $1 AND NOT revoked", &[&jti]).map_err(crate::db::err)?;
    if n == 0 && has_table(&mut db, "gk.token_children")? {
        n = db.execute("UPDATE gk.token_children SET revoked = true WHERE jti = $1 AND NOT revoked", &[&jti]).map_err(crate::db::err)?;
    }
    if n == 0 {
        if let Some((tenant, name)) = id.strip_prefix("key:").unwrap_or(id).split_once('/') {
            n = db
                .execute("UPDATE gk.api_keys SET revoked = true WHERE tenant = $1 AND name = $2 AND NOT revoked", &[&tenant, &name])
                .map_err(crate::db::err)?;
        }
    }
    if n == 0 {
        return Err(format!("nothing to revoke for {}", id));
    }
    notify(&mut db, "credentials")?;
    println!("revoked {} credential(s)", n);
    Ok(true)
}

pub fn rotate_key(tenant: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let now = business_now();
    let kid = format!("k{}{}", &fmt_time(now)[..4], &random_hex(2)?);
    let secret = random_hex(32)?;
    let mut tx = db.transaction().map_err(crate::db::err)?;
    let n = tx.execute("UPDATE gk.token_keys SET active = false WHERE tenant = $1 AND active", &[&tenant]).map_err(crate::db::err)?;
    if n == 0 && tx.query_opt("SELECT 1 FROM gk.tenants WHERE id = $1", &[&tenant]).map_err(crate::db::err)?.is_none() {
        return Err(format!("no tenant {}", tenant));
    }
    tx.execute(
        "INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES ($1, $2, decode($3, 'hex'), true)",
        &[&tenant, &kid, &secret],
    )
    .map_err(crate::db::err)?;
    tx.commit().map_err(crate::db::err)?;
    notify(&mut db, "credentials")?;
    println!("{}: new active key {}; the previous key verifies until it is retired (gatectl credentials retire-key)", tenant, kid);
    Ok(true)
}

pub fn retire_key(tenant: &str, kid: &str) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let n = db
        .execute("UPDATE gk.token_keys SET retired = true WHERE tenant = $1 AND kid = $2 AND NOT active", &[&tenant, &kid])
        .map_err(crate::db::err)?;
    if n == 0 {
        return Err(format!("{} has no rotated-out key {} (the active key cannot be retired)", tenant, kid));
    }
    notify(&mut db, "credentials")?;
    println!("{} {} retired: tokens it signed no longer verify", tenant, kid);
    Ok(true)
}
