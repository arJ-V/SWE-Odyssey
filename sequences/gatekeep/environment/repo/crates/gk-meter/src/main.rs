//! gk-meter, billable usage from the access records (ADR 0012, runbook metering.md).
//!
//! ```text
//! gk-meter day [DAYS] [--tenant T] [--excluded] [--json]   usage per tenant and tier
//! gk-meter export [DAYS] [--dir D | --out FILE] [--replace] the finance file and its exclusions
//! gk-meter rates                                             the rate card
//! gk-meter check                                             connect; the history's span
//! ```
//!
//! DAYS is `YYYY-MM-DD`, `FIRST..LAST`, `yesterday` (the default) or `today`. Every command that
//! reads the database takes `--rates FILE` (or `GK_METER_RATES`) for another rate card. Exit
//! status: 0, 2 on an error, 3 when `export` refuses (unrated usage, a day not over, a day outside
//! the history).
use gk_meter::args::Args;
use gk_meter::day::{Day, Days};
use gk_meter::rates::RateCard;
use gk_meter::usage::DayUsage;
use gk_meter::{csv, report, source, Accounts};
use std::path::PathBuf;
use tokio_postgres::Client;

fn fail(msg: &str) -> ! {
    eprintln!("gk-meter: {}", msg);
    std::process::exit(2);
}

fn refuse(msg: &str) -> ! {
    eprintln!("gk-meter: refused: {}", msg);
    std::process::exit(3);
}

const USAGE: &str = "gk-meter [day | export | rates | check]; docs/runbooks/metering.md";

#[tokio::main]
async fn main() {
    gk_core::clock::init_from_env();
    let words: Vec<String> = std::env::args().skip(1).collect();
    let (cmd, rest) = match words.split_first() {
        Some((c, r)) => (c.as_str(), r),
        None => fail(USAGE),
    };
    let result = match cmd {
        "day" => day(rest).await,
        "export" => export(rest).await,
        "rates" => rates(rest),
        "check" => check(rest).await,
        "-h" | "--help" | "help" => {
            println!("{}", USAGE);
            Ok(())
        }
        other => Err(format!("unknown command {}; {}", other, USAGE)),
    };
    if let Err(e) = result {
        fail(&e);
    }
}

struct Run {
    client: Client,
    accounts: Accounts,
    card: RateCard,
}

async fn open(args: &Args) -> Result<Run, String> {
    let card = RateCard::load(args.value("rates"))?;
    let client = source::connect().await?;
    let accounts = source::load_accounts(&client).await?;
    Ok(Run { client, accounts, card })
}

async fn load_days(run: &Run, days: Days) -> Result<Vec<DayUsage>, String> {
    let mut out = Vec::with_capacity(days.len() as usize);
    for d in days.iter() {
        let groups = source::load_day(&run.client, d).await?;
        let u = DayUsage::build(d, &groups, &run.card, &run.accounts);
        if !u.balances() {
            return Err(format!("{}: billed and excluded records do not add up to the day's records", d));
        }
        out.push(u);
    }
    Ok(out)
}

fn days_arg(args: &Args) -> Result<Days, String> {
    Days::parse(args.positional.first().map(String::as_str).unwrap_or("yesterday"))
}

async fn day(words: &[String]) -> Result<(), String> {
    let args = Args::parse(words, &["tenant", "rates"], &["excluded", "json"])?;
    args.at_most(1, "gk-meter day [DAYS]")?;
    let days = days_arg(&args)?;
    let run = open(&args).await?;
    let loaded = load_days(&run, days).await?;
    let mut total = if loaded.len() == 1 { loaded[0].clone() } else { DayUsage::sum(&loaded) };
    let mut label = days.to_string();
    if let Some(t) = args.value("tenant") {
        if run.accounts.plan_of(t).is_none() {
            return Err(format!("no tenant {}", t));
        }
        total = total.only(t);
        label = format!("{} {}", t, label);
    }
    if args.switch("json") {
        println!("{}", serde_json::to_string_pretty(&report::json(&total, &label, &run.card)).unwrap_or_default());
    } else {
        print!("{}", report::table(&total, &run.accounts, &run.card, &label, args.switch("excluded")));
        if !days.last.is_over() {
            println!("note: {} has not ended by the house clock; its numbers will still grow", days.last);
        }
    }
    Ok(())
}

async fn export(words: &[String]) -> Result<(), String> {
    let args = Args::parse(words, &["dir", "out", "rates"], &["replace"])?;
    args.at_most(1, "gk-meter export [DAYS]")?;
    let days = days_arg(&args)?;
    if !days.last.is_over() {
        refuse(&format!("{} has not ended by the house clock; a day is exported once it is over", days.last));
    }
    let run = open(&args).await?;
    match source::history_span(&run.client).await? {
        None => refuse("the access history is empty"),
        Some((first, _)) => {
            if days.first.start() < first {
                refuse(&format!(
                    "{} starts before the access history ({}); records are kept 14 days, so the day is incomplete",
                    days.first, first
                ));
            }
        }
    }
    let loaded = load_days(&run, days).await?;
    let unrated: Vec<String> = loaded.iter().flat_map(|u| u.unrated.iter().cloned()).collect::<std::collections::BTreeSet<_>>().into_iter().collect();
    if !unrated.is_empty() {
        refuse(&format!("usage on tiers the rate card does not name: {} (crates/gk-meter/rates.toml)", unrated.join(", ")));
    }
    let path = match (args.value("out"), args.value("dir")) {
        (Some(_), Some(_)) => return Err("--out or --dir, not both".into()),
        (Some(f), None) => PathBuf::from(f),
        (None, d) => csv::default_name(&PathBuf::from(d.unwrap_or(".")), days.first, days.last),
    };
    let replace = args.switch("replace");
    csv::write_atomically(&path, &csv::usage(&loaded, &run.accounts), replace)?;
    let excluded = csv::exclusions_name(&path);
    csv::write_atomically(&excluded, &csv::exclusions(&loaded), replace)?;
    let total = DayUsage::sum(&loaded);
    println!(
        "{}: {} rows, {} requests, {} units ({} records, {} not billed: {})",
        path.display(),
        total.lines.len(),
        report::n(total.billed_requests()),
        report::n(total.billed_units()),
        report::n(total.records),
        report::n(total.excluded_records()),
        excluded.display()
    );
    Ok(())
}

fn rates(words: &[String]) -> Result<(), String> {
    let args = Args::parse(words, &["rates"], &[])?;
    let card = RateCard::load(args.value("rates"))?;
    println!("rate card: {}", card.origin);
    for (tier, r) in card.tiers() {
        if r.billable {
            println!("  {:<10} {} unit(s) per request", tier, r.units);
        } else {
            println!("  {:<10} not billed", tier);
        }
    }
    Ok(())
}

async fn check(words: &[String]) -> Result<(), String> {
    let args = Args::parse(words, &["rates"], &[])?;
    let run = open(&args).await?;
    let internal = run.accounts.plans.values().filter(|p| p.as_str() == gk_meter::INTERNAL_PLAN).count();
    println!("tenants: {} ({} internal, never billed)", run.accounts.plans.len(), internal);
    println!("billing settings: {} tenant(s)", run.accounts.billing.len());
    match source::history_span(&run.client).await? {
        Some((a, b)) => println!("access history: {} .. {}", a, b),
        None => println!("access history: empty"),
    }
    println!("today (house clock): {}{}", Day::today(), if gk_core::clock::is_manual() { ", manual clock" } else { "" });
    println!("rate card: {}", run.card.origin);
    Ok(())
}
