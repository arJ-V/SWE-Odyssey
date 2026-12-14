//! Postgres with the caller's libpq settings: PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD or
//! PGPASSFILE, PGOPTIONS.
use postgres::{Client, Config, NoTls};

fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

fn pgpass_fields(line: &str) -> Vec<String> {
    let mut fields = vec![String::new()];
    let mut chars = line.chars();
    while let Some(c) = chars.next() {
        match c {
            '\\' => {
                if let (Some(n), Some(last)) = (chars.next(), fields.last_mut()) {
                    last.push(n);
                }
            }
            ':' => fields.push(String::new()),
            c => {
                if let Some(last) = fields.last_mut() {
                    last.push(c);
                }
            }
        }
    }
    fields
}

fn pgpass(host: &str, port: &str, db: &str, user: &str) -> Option<String> {
    let file = env("PGPASSFILE").or_else(|| env("HOME").map(|h| format!("{}/.pgpass", h)))?;
    let text = std::fs::read_to_string(file).ok()?;
    text.lines().filter(|l| !l.trim().is_empty() && !l.starts_with('#')).find_map(|line| {
        let f = pgpass_fields(line);
        let ok = |p: &str, v: &str| p == "*" || p == v;
        (f.len() == 5 && ok(&f[0], host) && ok(&f[1], port) && ok(&f[2], db) && ok(&f[3], user)).then(|| f[4].clone())
    })
}

pub fn connect() -> Result<Client, String> {
    let host = env("PGHOST").unwrap_or_else(|| "localhost".into());
    let port = env("PGPORT").unwrap_or_else(|| "5432".into());
    let db = env("PGDATABASE").unwrap_or_else(|| "gatekeep".into());
    let user = env("PGUSER").unwrap_or_else(|| "builder".into());
    let mut c = Config::new();
    c.host(&host).port(port.parse().map_err(|_| format!("PGPORT {}", port))?).dbname(&db).user(&user).application_name("gatectl");
    if let Some(o) = env("PGOPTIONS") {
        c.options(&o);
    }
    if let Some(p) = env("PGPASSWORD").or_else(|| pgpass(&host, &port, &db, &user)) {
        c.password(p);
    }
    c.connect(NoTls).map_err(|e| format!("database {}@{}:{}/{}: {}", user, host, port, db, e))
}

pub fn err(e: postgres::Error) -> String {
    match e.as_db_error() {
        Some(d) => format!("{}{}", d.message(), d.detail().map(|x| format!(" ({})", x)).unwrap_or_default()),
        None => e.to_string(),
    }
}
