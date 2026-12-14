//! gk-console, the operations console (docs/console/README.md): `127.0.0.1:9902` unless
//! `GK_CONSOLE_ADDR` says otherwise; the environment it reads is in config.rs.
//!
//! ```text
//! gk-console                 serve
//! gk-console check           load the configuration and the operator file, connect, exit
//! gk-console hash-token      read a console token on stdin, print the token_sha256 for the operator file
//! gk-console new-token       print a new console token and its token_sha256
//! ```
use gk_console::config::Config;
use gk_console::operators::{Registry, TOKEN_PREFIX};
use gk_console::{random, App};
use std::io::Read;

fn fail(msg: &str) -> ! {
    eprintln!("gk-console: {}", msg);
    std::process::exit(2);
}

fn operators(config: &Config) -> Registry {
    match &config.operators {
        Some(path) => match Registry::load(path) {
            Ok(r) if r.is_empty() => fail(&format!("{}: no operator is enabled", path.display())),
            Ok(r) => r,
            Err(e) => fail(&e),
        },
        None => {
            let Some(file) = config.dev_token_file() else {
                fail("no GK_CONSOLE_OPERATORS and no repository to keep a development token in (set GK_REPO)");
            };
            let token = Registry::development_token(&file).unwrap_or_else(|e| fail(&e));
            let user = std::env::var("USER").or_else(|_| std::env::var("PGUSER")).unwrap_or_default();
            eprintln!("gk-console: development operator; token in {}", file.display());
            Registry::development(&user, &token)
        }
    }
}

#[tokio::main]
async fn main() {
    gk_core::clock::init_from_env();
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        None | Some("serve") => serve().await,
        Some("check") => check().await,
        Some("hash-token") => {
            let mut token = String::new();
            if std::io::stdin().read_to_string(&mut token).is_err() {
                fail("cannot read the token on stdin");
            }
            let token = token.trim();
            if !token.starts_with(TOKEN_PREFIX) {
                fail(&format!("a console token starts with {}", TOKEN_PREFIX));
            }
            println!("{}", random::sha256_hex(token));
        }
        Some("new-token") => {
            let token = format!("{}{}", TOKEN_PREFIX, random::url_safe(24).unwrap_or_else(|e| fail(&e.to_string())));
            println!("token        {}", token);
            println!("token_sha256 {}", random::sha256_hex(&token));
        }
        Some("-h") | Some("--help") | Some("help") => {
            println!("gk-console [serve | check | hash-token | new-token]; docs/console/README.md");
        }
        Some(other) => fail(&format!("unknown command {} (serve, check, hash-token, new-token)", other)),
    }
}

async fn check() {
    let config = Config::from_env().unwrap_or_else(|e| fail(&e));
    let ops = operators(&config);
    let app = App::new(config, ops);
    match app.pool.get().await {
        Ok(c) => match c.query_one("SELECT count(*) FROM gk.tenants", &[]).await {
            Ok(r) => println!("database {}: {} tenant(s)", app.config.database, r.get::<_, i64>(0)),
            Err(e) => fail(&format!("database {}: {}", app.config.database, e)),
        },
        Err(e) => fail(&e.to_string()),
    }
    match app.gateway.snapshot().await {
        Ok(s) => println!("gateway {}: generation {}", app.gateway.base(), s.generation),
        Err(e) => println!("gateway: not reachable ({})", e),
    }
    println!("operators: {}", app.operators.names().join(", "));
    match &app.config.repo {
        Some(r) => println!("repository: {}", r.display()),
        None => println!("repository: none (policy status will not compare with files)"),
    }
}

async fn serve() {
    let config = Config::from_env().unwrap_or_else(|e| fail(&e));
    let ops = operators(&config);
    let addr = config.addr;
    if !addr.ip().is_loopback() && ops.development {
        fail(&format!("{} is not a loopback address; the development operator only serves on 127.0.0.1", addr));
    }
    let app = App::new(config, ops);
    let listener = match tokio::net::TcpListener::bind(addr).await {
        Ok(l) => l,
        Err(e) => fail(&format!("cannot bind {}: {}", addr, e)),
    };
    eprintln!(
        "gk-console: on {}, database {}, {} operator(s){}, gateway admin {}",
        addr,
        app.config.database,
        app.operators.len(),
        if app.config.read_only { ", read-only" } else { "" },
        app.gateway.base()
    );
    if let Err(e) = axum::serve(listener, gk_console::web::router(app)).await {
        fail(&format!("serving: {}", e));
    }
}
