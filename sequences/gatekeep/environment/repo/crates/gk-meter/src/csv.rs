//! The finance file (ADR 0012): one CSV row per day, tenant and tier with usage, in that order,
//! RFC 4180 (comma separated, `\r\n` line ends, a field quoted when it holds a comma, a quote or a
//! line end). The header is the contract with finance's import; a change to it is a change to
//! their importer first (runbook metering.md).
//!
//! The file is written beside its final name and renamed into place, so an importer never reads half
//! a file, and an existing file is replaced only when the run says so (`--replace`).
use crate::day::Day;
use crate::usage::DayUsage;
use crate::Accounts;
use std::io::Write;
use std::path::{Path, PathBuf};

pub const USAGE_HEADER: [&str; 8] = ["day", "tenant", "plan", "currency", "tier", "requests", "units_each", "units"];
pub const EXCLUSIONS_HEADER: [&str; 4] = ["day", "tenant", "reason", "records"];

/// One field, quoted if it must be.
pub fn field(value: &str) -> String {
    if value.contains([',', '"', '\r', '\n']) || value.starts_with(' ') || value.ends_with(' ') {
        format!("\"{}\"", value.replace('"', "\"\""))
    } else {
        value.to_string()
    }
}

pub fn row(fields: &[&str]) -> String {
    let mut s = fields.iter().map(|f| field(f)).collect::<Vec<_>>().join(",");
    s.push_str("\r\n");
    s
}

/// The usage rows of the given days, header first.
pub fn usage(days: &[DayUsage], accounts: &Accounts) -> String {
    let mut out = row(&USAGE_HEADER);
    for u in days {
        let day = u.day.map(|d| d.to_string()).unwrap_or_default();
        for ((tenant, tier), line) in &u.lines {
            let plan = accounts.plan_of(tenant).unwrap_or("");
            let (requests, each, units) = (line.requests.to_string(), line.units_each.to_string(), line.units.to_string());
            out.push_str(&row(&[&day, tenant, plan, accounts.currency_of(tenant), tier, &requests, &each, &units]));
        }
    }
    out
}

/// What was not billed, per day, caller and reason: the file finance hands support when a tenant
/// asks why its invoice is lower than its own request count. A caller of "" is records with no
/// credential's tenant.
pub fn exclusions(days: &[DayUsage]) -> String {
    let mut out = row(&EXCLUSIONS_HEADER);
    for u in days {
        let day = u.day.map(|d| d.to_string()).unwrap_or_default();
        for ((caller, reason), n) in &u.excluded_by_caller {
            out.push_str(&row(&[&day, caller, reason.name(), &n.to_string()]));
        }
    }
    out
}

/// `usage-<first>[_<last>].csv` in `dir`.
pub fn default_name(dir: &Path, first: Day, last: Day) -> PathBuf {
    if first == last {
        dir.join(format!("usage-{}.csv", first))
    } else {
        dir.join(format!("usage-{}_{}.csv", first, last))
    }
}

/// The exclusions file that goes with a usage file: `usage-X.csv` beside `usage-X.excluded.csv`.
pub fn exclusions_name(usage: &Path) -> PathBuf {
    let stem = usage.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "usage".into());
    usage.with_file_name(format!("{}.excluded.csv", stem))
}

/// Write `text` to `path` through a sibling file and a rename.
pub fn write_atomically(path: &Path, text: &str, replace: bool) -> Result<(), String> {
    if path.exists() && !replace {
        return Err(format!("{} exists; pass --replace to write it again", path.display()));
    }
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let partial = path.with_file_name(format!(".{}.partial", name));
    let result = (|| {
        let mut f = std::fs::File::create(&partial)?;
        f.write_all(text.as_bytes())?;
        f.sync_all()?;
        std::fs::rename(&partial, path)
    })();
    if let Err(e) = result {
        let _ = std::fs::remove_file(&partial);
        return Err(format!("{}: {}", path.display(), e));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rates::RateCard;
    use crate::rule::Group;

    /// Rows of fields, for files with nothing quoted.
    fn split(text: &str) -> Vec<Vec<String>> {
        text.split_terminator("\r\n").map(|l| l.split(',').map(str::to_string).collect()).collect()
    }

    #[test]
    fn fields_are_quoted_only_when_they_must_be() {
        assert_eq!(field("t-acme"), "t-acme");
        assert_eq!(field("a,b"), "\"a,b\"");
        assert_eq!(field("say \"hi\""), "\"say \"\"hi\"\"\"");
        assert_eq!(field("two\nlines"), "\"two\nlines\"");
        assert_eq!(row(&["a", "b,c"]), "a,\"b,c\"\r\n");
    }

    #[test]
    fn the_usage_file_has_the_contract_header_and_one_row_per_line() {
        let mut accounts = Accounts::default();
        accounts.plans.insert("t-acme".into(), "enterprise".into());
        accounts.billing.entry("t-acme".into()).or_default().insert("currency".into(), "EUR".into());
        let groups = vec![
            Group { caller: Some("t-acme".into()), route: Some("orders".into()), tier: Some("standard".into()), status: 200, code: None, count: 12 },
            Group { caller: Some("t-acme".into()), route: Some("files-bulk".into()), tier: Some("bulk".into()), status: 200, code: None, count: 1 },
            Group { caller: Some("t-acme".into()), route: Some("orders".into()), tier: Some("standard".into()), status: 403, code: Some("policy_denied".into()), count: 4 },
        ];
        let u = DayUsage::build(Day::parse("2026-02-24").unwrap(), &groups, &RateCard::built_in(), &accounts);
        let rows = split(&usage(&[u.clone()], &accounts));
        assert_eq!(rows[0], USAGE_HEADER.to_vec());
        assert_eq!(rows[1], vec!["2026-02-24", "t-acme", "enterprise", "EUR", "bulk", "1", "25", "25"]);
        assert_eq!(rows[2], vec!["2026-02-24", "t-acme", "enterprise", "EUR", "standard", "12", "1", "12"]);
        assert_eq!(rows.len(), 3);
        let ex = split(&exclusions(&[u]));
        assert_eq!(ex[1], vec!["2026-02-24", "t-acme", "refused", "4"]);
    }

    #[test]
    fn names_and_atomic_writes() {
        let d = Day::parse("2026-02-24").unwrap();
        assert_eq!(default_name(Path::new("/x"), d, d), PathBuf::from("/x/usage-2026-02-24.csv"));
        assert_eq!(default_name(Path::new("/x"), d, d.next()), PathBuf::from("/x/usage-2026-02-24_2026-02-25.csv"));
        assert_eq!(exclusions_name(Path::new("/x/usage-2026-02-24.csv")), PathBuf::from("/x/usage-2026-02-24.excluded.csv"));

        let dir = std::env::temp_dir().join(format!("gk-meter-csv-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("usage.csv");
        let _ = std::fs::remove_file(&p);
        write_atomically(&p, "a\r\n", false).unwrap();
        assert!(write_atomically(&p, "b\r\n", false).unwrap_err().contains("--replace"));
        write_atomically(&p, "b\r\n", true).unwrap();
        assert_eq!(std::fs::read_to_string(&p).unwrap(), "b\r\n");
        assert!(!dir.join(".usage.csv.partial").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
