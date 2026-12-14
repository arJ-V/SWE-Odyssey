//! `gatectl traffic`: the access records (ADR 0010, `audit.access`), filtered, newest first, or
//! grouped with counts.
use crate::token::business_now;
use postgres::types::ToSql;

#[derive(Debug, Default, Clone)]
pub struct Filter {
    pub tenant: Option<String>,
    pub from_tenant: Option<String>,
    pub actor: Option<String>,
    pub route: Option<String>,
    pub tier: Option<String>,
    pub method: Option<String>,
    pub status: Option<i32>,
    pub code: Option<String>,
    pub decided_by: Option<String>,
    pub path: Option<String>,
    pub encoded: bool,
    pub refused: bool,
    pub since: Option<String>,
    pub day: Option<String>,
    pub group_by: Option<String>,
    pub limit: i64,
    pub oldest_first: bool,
}

const GROUPS: &[(&str, &str)] = &[
    ("actor", "coalesce(actor, '-')"),
    ("actor-tenant", "coalesce(actor_tenant, '-')"),
    ("tenant", "coalesce(tenant, '-')"),
    ("route", "coalesce(route, '-')"),
    ("tier", "coalesce(tier, '-')"),
    ("status", "status::text"),
    ("code", "coalesce(code, '-')"),
    ("decided-by", "coalesce(decided_by, '-')"),
    ("method", "method"),
    ("day", "to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD')"),
    ("hour", "to_char(at AT TIME ZONE 'UTC', 'HH24')"),
    ("path", "coalesce(path, '-')"),
    ("raw-target", "raw_target"),
];

fn seconds(text: &str) -> Result<i64, String> {
    let t = text.trim();
    let (num, unit) = t.split_at(t.find(|c: char| !c.is_ascii_digit()).unwrap_or(t.len()));
    let n: i64 = num.parse().map_err(|_| format!("--since {}: use 90m, 6h, 2d", text))?;
    Ok(n * match unit {
        "" | "s" => 1,
        "m" => 60,
        "h" => 3600,
        "d" => 86_400,
        _ => return Err(format!("--since {}: use 90m, 6h, 2d", text)),
    })
}

pub fn run(f: &Filter) -> Result<bool, String> {
    let mut db = crate::db::connect()?;
    let mut clauses: Vec<String> = Vec::new();
    let mut params: Vec<Box<dyn ToSql + Sync>> = Vec::new();
    fn add(clauses: &mut Vec<String>, params: &mut Vec<Box<dyn ToSql + Sync>>, clause: &str, v: Box<dyn ToSql + Sync>) {
        params.push(v);
        clauses.push(clause.replace('?', &format!("${}", params.len())));
    }
    if let Some(v) = &f.tenant {
        add(&mut clauses, &mut params, "tenant = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.from_tenant {
        add(&mut clauses, &mut params, "actor_tenant = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.actor {
        add(&mut clauses, &mut params, "actor = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.route {
        add(&mut clauses, &mut params, "route = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.tier {
        add(&mut clauses, &mut params, "tier = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.method {
        add(&mut clauses, &mut params, "method = upper(?)", Box::new(v.clone()));
    }
    if let Some(v) = f.status {
        add(&mut clauses, &mut params, "status = ?", Box::new(v));
    }
    if let Some(v) = &f.code {
        add(&mut clauses, &mut params, "code = ?", Box::new(v.clone()));
    }
    if let Some(v) = &f.decided_by {
        // `route/bulk` matches every version, `route/bulk@1` one.
        if v.contains('@') {
            add(&mut clauses, &mut params, "decided_by = ?", Box::new(v.clone()));
        } else {
            add(&mut clauses, &mut params, "split_part(decided_by, '@', 1) = ?", Box::new(v.clone()));
        }
    }
    if let Some(v) = &f.path {
        add(&mut clauses, &mut params, "(path LIKE ? || '%')", Box::new(v.clone()));
    }
    if f.encoded {
        clauses.push("raw_target ~* '%2f'".into());
    }
    if f.refused {
        clauses.push("status >= 400".into());
    }
    if let Some(s) = &f.since {
        let from = (business_now() - seconds(s)?) as f64;
        add(&mut clauses, &mut params, "at >= to_timestamp(?)", Box::new(from));
    }
    if let Some(d) = &f.day {
        let start = crate::token::parse_rfc3339(&format!("{}T00:00:00Z", d)).ok_or_else(|| format!("--day {}: use YYYY-MM-DD", d))? as f64;
        add(&mut clauses, &mut params, "at >= to_timestamp(?)", Box::new(start));
        add(&mut clauses, &mut params, "at < to_timestamp(?)", Box::new(start + 86_400.0));
    }
    let filter = if clauses.is_empty() { String::new() } else { format!("WHERE {}", clauses.join(" AND ")) };
    let refs: Vec<&(dyn ToSql + Sync)> = params.iter().map(|b| b.as_ref()).collect();
    let limit = f.limit.max(1);
    if let Some(g) = &f.group_by {
        let mut exprs = Vec::new();
        for name in g.split(',') {
            let Some((_, e)) = GROUPS.iter().find(|(n, _)| *n == name.trim()) else {
                return Err(format!("--group-by {}: one or more of {}", name, GROUPS.iter().map(|(n, _)| *n).collect::<Vec<_>>().join(", ")));
            };
            exprs.push(*e);
        }
        let cols = exprs.iter().enumerate().map(|(i, e)| format!("{} AS g{}", e, i)).collect::<Vec<_>>().join(", ");
        let by = (0..exprs.len()).map(|i| format!("g{}", i)).collect::<Vec<_>>().join(", ");
        let sql = format!(
            "SELECT {cols}, count(*), to_char(min(at) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), \
             to_char(max(at) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') \
             FROM audit.access {filter} GROUP BY {by} ORDER BY count(*) DESC, {by} LIMIT {limit}"
        );
        let rows = db.query(sql.as_str(), &refs).map_err(crate::db::err)?;
        println!("{:>8}  {:20} {:20}  {}", "count", "first", "last", g);
        for r in &rows {
            let n = exprs.len();
            let keys: Vec<String> = (0..n).map(|i| r.get::<_, String>(i)).collect();
            let (count, first, last): (i64, String, String) = (r.get(n), r.get(n + 1), r.get(n + 2));
            println!("{:>8}  {:20} {:20}  {}", count, first, last, keys.join("  "));
        }
        eprintln!("{} group(s)", rows.len());
        return Ok(true);
    }
    let order = if f.oldest_first { "ASC" } else { "DESC" };
    let sql = format!(
        "SELECT to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), status, coalesce(code, ''), method, raw_target, \
         coalesce(route, '-'), coalesce(tenant, '-'), coalesce(actor, '-'), coalesce(decided_by, '-'), correlation_id \
         FROM audit.access {filter} ORDER BY at {order}, id {order} LIMIT {limit}"
    );
    let rows = db.query(sql.as_str(), &refs).map_err(crate::db::err)?;
    for r in &rows {
        let (at, status, code, method, target, route, tenant, actor, decided, cid): (String, i32, String, String, String, String, String, String, String, String) =
            (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5), r.get(6), r.get(7), r.get(8), r.get(9));
        println!(
            "{} {} {:<20} {} {}  route={} tenant={} actor={} decided_by={} {}",
            at,
            status,
            if code.is_empty() { "-".to_string() } else { code },
            method,
            target,
            route,
            tenant,
            actor,
            decided,
            cid
        );
    }
    eprintln!("{} record(s) (-n for more, --group-by to count)", rows.len());
    Ok(true)
}
