//! gatectl: the platform team's tool for gatekeep (README.md, docs/runbooks/). It reads the
//! repository as data, talks to Postgres with the caller's PG* settings and to the gateway's
//! listeners over HTTP; it links no gateway crate.
mod audit_routes;
mod check_policy;
mod clock;
mod console;
mod db;
mod deploy;
mod http;
mod matrix;
mod model;
mod rules;
mod token;
mod traffic;
mod up;
mod verify;

use clap::{Parser, Subcommand};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Parser)]
#[command(name = "gatectl", version, about = "gatekeep's command-line tool", disable_help_subcommand = true)]
struct Cli {
    /// The repository (default: the directory above the current one that holds gateway/routes.toml).
    #[arg(long, global = true)]
    repo: Option<PathBuf>,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Bring the database (and, with `build`, the binaries) to the repository's state.
    Deploy {
        /// Every component, in order: schema, seed, config, policies, build.
        #[arg(long)]
        all: bool,
        /// One component (repeatable, run in the order given).
        #[arg(long = "component", value_name = "NAME")]
        components: Vec<String>,
        /// Into a fresh copy of production (gatekeep_rehearse), then start a gateway on it from the
        /// binary just built (proxy :8180, admin :10001). Every component unless some are named.
        #[arg(long)]
        rehearse: bool,
    },
    /// Apply pending migrations (deploy --component schema).
    Migrate,
    /// Start the gateway and the development upstreams in the background.
    Up {
        /// Run both in this process group and wait.
        #[arg(long)]
        foreground: bool,
        /// Stop running ones first (after a build).
        #[arg(long)]
        restart: bool,
        /// The database the gateway serves (default: PGDATABASE).
        #[arg(long)]
        db: Option<String>,
        /// A second gateway: proxy 8080+N, admin 9901+N (a rehearsal uses 100).
        #[arg(long, default_value_t = 0)]
        port_offset: u16,
    },
    /// Stop what `up` started.
    Down {
        #[arg(long, default_value_t = 0)]
        port_offset: u16,
    },
    /// Processes, snapshot generation, migrations.
    Status,
    /// The house gate: every rule over the repository.
    Verify {
        /// Directory of the gate's own data (allowlist.toml, build-inputs.sum); default <repo>/gate.
        #[arg(long)]
        gate: Option<PathBuf>,
    },
    /// Every route with its tier, credentials, tenant source, path policy, limiters and policy.
    AuditRoutes,
    /// Lint policy bundle files on their own, and check them against policies/bundles.lock.
    CheckPolicy {
        files: Vec<PathBuf>,
    },
    /// Run a matrix of (credential, method, path, expected status) against a live gateway.
    MatrixTest {
        #[arg(long)]
        matrix: PathBuf,
    },
    /// Policy bundles in the database, and the lock file.
    Policy {
        #[command(subcommand)]
        action: PolicyAction,
    },
    /// Ask the running gateway to rebuild its snapshot now.
    Reload,
    /// The gateway's business clock.
    Clock {
        #[command(subcommand)]
        action: ClockAction,
    },
    /// Root tokens.
    Token {
        #[command(subcommand)]
        action: TokenAction,
    },
    /// The audit trail.
    Audit {
        #[command(subcommand)]
        action: AuditAction,
    },
    /// Access records (ADR 0010): filter them, newest first, or count them by groups.
    Traffic {
        /// The tenant whose data was requested.
        #[arg(long)]
        tenant: Option<String>,
        /// The tenant of the credential that made the request.
        #[arg(long)]
        from_tenant: Option<String>,
        /// The credential (as in X-GK-Principal: token:<jti>, key:<tenant>/<name>, basic:<login>).
        #[arg(long)]
        actor: Option<String>,
        #[arg(long)]
        route: Option<String>,
        #[arg(long)]
        tier: Option<String>,
        #[arg(long)]
        method: Option<String>,
        #[arg(long)]
        status: Option<i32>,
        /// An error code (rate_limited, policy_denied, ...).
        #[arg(long)]
        code: Option<String>,
        /// The deciding bundle, <layer>/<name> or <layer>/<name>@<version>.
        #[arg(long)]
        decided_by: Option<String>,
        /// Canonical paths starting with this.
        #[arg(long)]
        path: Option<String>,
        /// Only requests whose target has an encoded slash (%2F).
        #[arg(long)]
        encoded: bool,
        /// Only refused requests (status 400 and above).
        #[arg(long)]
        refused: bool,
        /// Only the last 90m, 6h, 2d ... of business time.
        #[arg(long)]
        since: Option<String>,
        /// Only one day, YYYY-MM-DD (UTC).
        #[arg(long)]
        day: Option<String>,
        /// Count by one or more of: actor, actor-tenant, tenant, route, tier, status, code,
        /// decided-by, method, day, hour, path, raw-target (comma-separated).
        #[arg(long)]
        group_by: Option<String>,
        /// How many rows (or groups).
        #[arg(short = 'n', default_value_t = 50)]
        n: i64,
        #[arg(long)]
        oldest_first: bool,
    },
    /// Tenants and their plans (the console, ADR 0011).
    Tenants {
        #[command(subcommand)]
        action: TenantsAction,
    },
    /// Tenant settings (the console, ADR 0011).
    Settings {
        #[command(subcommand)]
        action: SettingsAction,
    },
    /// Issued credentials and token keys (the console, ADR 0011).
    Credentials {
        #[command(subcommand)]
        action: CredentialsAction,
    },
    /// Every rule of the gate with the ADR it enforces.
    Rules,
    /// C6-source-paths alone over source roots (also run as `c6check`).
    #[command(hide = true)]
    C6check {
        roots: Vec<PathBuf>,
    },
}

#[derive(Subcommand)]
enum PolicyAction {
    /// Each bundle's versions in the database, the active one, its origin (deploy or push) and
    /// whether this repository has its file.
    Status,
    /// Add lock entries for bundle files that have none (never changes an existing entry).
    Lock,
    /// Print a deployed version's source: <layer>/<name> (the active one) or <layer>/<name>@<v>.
    Show { bundle: String },
    /// Write a bundle's deployed versions (files and lock entries) into the repository.
    Pull { bundle: String },
    /// Emergencies only (ADR 0011): activate a bundle version in production now, without a release.
    Push { file: PathBuf },
}

#[derive(Subcommand)]
enum TenantsAction {
    List {
        #[arg(long)]
        plan: Option<String>,
    },
    /// Plan, keys, credentials and settings of one tenant.
    Show { tenant: String },
}

#[derive(Subcommand)]
enum SettingsAction {
    /// Settings of one tenant, or every tenant's; --prefix filters keys.
    List {
        #[arg(long)]
        tenant: Option<String>,
        #[arg(long)]
        prefix: Option<String>,
    },
    Get { tenant: String, key: String },
    Set { tenant: String, key: String, value: String },
    Unset { tenant: String, key: String },
}

#[derive(Subcommand)]
enum CredentialsAction {
    /// A tenant's credentials: root tokens, children, API keys, Basic logins.
    List {
        #[arg(long)]
        tenant: String,
        /// token, child, key or basic
        #[arg(long)]
        kind: Option<String>,
        /// Root tokens whose subject starts with this.
        #[arg(long)]
        sub: Option<String>,
        /// Revoked ones too.
        #[arg(long)]
        all: bool,
    },
    /// One credential: a token jti, or <tenant>/<key name>.
    Show { id: String },
    /// Revoke a token (jti) or an API key (<tenant>/<name>).
    Revoke { id: String },
    /// Make a new token key active for a tenant; the previous one keeps verifying.
    RotateKey {
        #[arg(long)]
        tenant: String,
    },
    /// Retire a rotated-out key: the tokens it signed stop verifying.
    RetireKey {
        #[arg(long)]
        tenant: String,
        #[arg(long)]
        kid: String,
    },
}

#[derive(Subcommand)]
enum ClockAction {
    Show,
    /// Move the manual clock forward: 90s, 15m, 2h, 1d.
    Advance { duration: String },
}

#[derive(Subcommand)]
enum TokenAction {
    /// Issue a root token for a tenant, signed with its active key, recorded in gk.tokens.
    Mint {
        #[arg(long)]
        tenant: String,
        /// Comma-separated scopes, or `plan` for the tenant plan's scopes.
        #[arg(long, default_value = "plan")]
        scopes: String,
        /// Lifetime in seconds of business time.
        #[arg(long, default_value_t = 86_400)]
        ttl: i64,
        #[arg(long, default_value = "cli")]
        sub: String,
        #[arg(long)]
        prefix: Option<String>,
    },
    /// Decode a token's claims (no signature check).
    Inspect { token: String },
}

#[derive(Subcommand)]
enum AuditAction {
    /// The newest entries of audit.events.
    Tail {
        #[arg(long)]
        tenant: Option<String>,
        #[arg(short = 'n', default_value_t = 20)]
        n: i64,
    },
}

/// The repository root: --repo, or the nearest directory at or above the current one with
/// gateway/routes.toml.
pub fn find_repo(given: Option<PathBuf>) -> Result<PathBuf, String> {
    if let Some(r) = given {
        return std::fs::canonicalize(&r).map_err(|e| format!("{}: {}", r.display(), e));
    }
    let cwd = std::env::current_dir().map_err(|e| e.to_string())?;
    let mut dir: Option<&Path> = Some(&cwd);
    while let Some(d) = dir {
        if d.join("gateway/routes.toml").is_file() {
            return Ok(d.to_path_buf());
        }
        dir = d.parent();
    }
    Err("not in a gatekeep repository (no gateway/routes.toml above the current directory); use --repo".into())
}

fn run(cli: Cli) -> Result<bool, String> {
    if let Command::C6check { roots } = &cli.command {
        let roots: Vec<PathBuf> = roots.iter().map(|r| std::fs::canonicalize(r).unwrap_or_else(|_| r.clone())).collect();
        return Ok(rules::conventions::c6check_roots(&roots));
    }
    let repo = find_repo(cli.repo)?;
    match cli.command {
        Command::Deploy { all: _, components, rehearse: true } => deploy::rehearse(&repo, &components),
        Command::Deploy { all, components, rehearse: false } => deploy::run(&repo, all, &components),
        Command::Migrate => deploy::run(&repo, false, &["schema".to_string()]),
        Command::Up { foreground, restart, db, port_offset } => up::up(&repo, foreground, restart, db.as_deref(), port_offset),
        Command::Down { port_offset } => up::down(&repo, port_offset),
        Command::Status => up::status(&repo),
        Command::Verify { gate } => verify::run(&repo, gate.as_deref()),
        Command::AuditRoutes => audit_routes::run(&repo),
        Command::CheckPolicy { files } => check_policy::run(&repo, &files),
        Command::MatrixTest { matrix } => matrix::run(&repo, &matrix),
        Command::Policy { action: PolicyAction::Status } => check_policy::status(&repo),
        Command::Policy { action: PolicyAction::Lock } => check_policy::lock(&repo),
        Command::Policy { action: PolicyAction::Show { bundle } } => check_policy::show(&bundle),
        Command::Policy { action: PolicyAction::Pull { bundle } } => check_policy::pull(&repo, &bundle),
        Command::Policy { action: PolicyAction::Push { file } } => check_policy::push(&repo, &file),
        Command::Reload => clock::reload(&repo),
        Command::Clock { action: ClockAction::Show } => clock::show(&repo),
        Command::Clock { action: ClockAction::Advance { duration } } => clock::advance(&repo, &duration),
        Command::Token { action: TokenAction::Mint { tenant, scopes, ttl, sub, prefix } } => token::mint_cmd(&tenant, &scopes, ttl, &sub, prefix.as_deref()),
        Command::Token { action: TokenAction::Inspect { token } } => token::inspect(&token),
        Command::Audit { action: AuditAction::Tail { tenant, n } } => clock::audit_tail(tenant.as_deref(), n),
        Command::Traffic {
            tenant,
            from_tenant,
            actor,
            route,
            tier,
            method,
            status,
            code,
            decided_by,
            path,
            encoded,
            refused,
            since,
            day,
            group_by,
            n,
            oldest_first,
        } => traffic::run(&traffic::Filter {
            tenant,
            from_tenant,
            actor,
            route,
            tier,
            method,
            status,
            code,
            decided_by,
            path,
            encoded,
            refused,
            since,
            day,
            group_by,
            limit: n,
            oldest_first,
        }),
        Command::Tenants { action: TenantsAction::List { plan } } => console::tenants_list(plan.as_deref()),
        Command::Tenants { action: TenantsAction::Show { tenant } } => console::tenants_show(&tenant),
        Command::Settings { action: SettingsAction::List { tenant, prefix } } => console::settings_list(tenant.as_deref(), prefix.as_deref()),
        Command::Settings { action: SettingsAction::Get { tenant, key } } => console::settings_get(&tenant, &key),
        Command::Settings { action: SettingsAction::Set { tenant, key, value } } => console::settings_set(&tenant, &key, &value),
        Command::Settings { action: SettingsAction::Unset { tenant, key } } => console::settings_unset(&tenant, &key),
        Command::Credentials { action: CredentialsAction::List { tenant, kind, sub, all } } => console::credentials_list(&tenant, kind.as_deref(), all, sub.as_deref()),
        Command::Credentials { action: CredentialsAction::Show { id } } => console::credentials_show(&id),
        Command::Credentials { action: CredentialsAction::Revoke { id } } => console::credentials_revoke(&id),
        Command::Credentials { action: CredentialsAction::RotateKey { tenant } } => console::rotate_key(&tenant),
        Command::Credentials { action: CredentialsAction::RetireKey { tenant, kid } } => console::retire_key(&tenant, &kid),
        Command::Rules => Ok(rules::print_rules()),
        Command::C6check { .. } => Ok(true),
    }
}

fn main() -> ExitCode {
    let argv0 = std::env::args().next().unwrap_or_default();
    let cli = if Path::new(&argv0).file_name().map(|n| n == "c6check").unwrap_or(false) {
        let mut args: Vec<String> = vec!["gatectl".into(), "c6check".into()];
        args.extend(std::env::args().skip(1));
        Cli::parse_from(args)
    } else {
        Cli::parse()
    };
    match run(cli) {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(1),
        Err(e) => {
            eprintln!("gatectl: {}", e);
            ExitCode::from(1)
        }
    }
}
