//! gatekeep, the API gateway: the proxy listener (127.0.0.1:8080, GK_PROXY_ADDR) and the admin
//! listener (127.0.0.1:9901, GK_ADMIN_ADDR). Configuration comes from the database as one snapshot
//! (ADR 0001); see README.md for the environment it reads.
mod admin;
mod explain;
mod layers;
mod listen;
mod local;
mod oauth;
mod proxy;
mod router;
mod stack;

use std::net::SocketAddr;

fn addr(var: &str, default: &str) -> Option<SocketAddr> {
    std::env::var(var).unwrap_or_else(|_| default.to_string()).parse().ok()
}

#[tokio::main]
async fn main() {
    gk_core::clock::init_from_env();
    let (Some(proxy_addr), Some(admin_addr)) = (addr("GK_PROXY_ADDR", "127.0.0.1:8080"), addr("GK_ADMIN_ADDR", "127.0.0.1:9901")) else {
        eprintln!("gatekeep: GK_PROXY_ADDR and GK_ADMIN_ADDR must be host:port");
        std::process::exit(2);
    };
    let (audit_tx, audit_rx) = tokio::sync::mpsc::unbounded_channel();
    gk_core::audit::install(audit_tx);
    tokio::spawn(listen::audit_writer(audit_rx));
    let (access_tx, access_rx) = tokio::sync::mpsc::unbounded_channel();
    gk_core::access::install(access_tx);
    tokio::spawn(listen::access_writer(access_rx));
    tokio::spawn(listen::run());
    let proxy = match tokio::net::TcpListener::bind(proxy_addr).await {
        Ok(l) => l,
        Err(e) => {
            eprintln!("gatekeep: cannot bind {}: {}", proxy_addr, e);
            std::process::exit(1);
        }
    };
    let admin = match tokio::net::TcpListener::bind(admin_addr).await {
        Ok(l) => l,
        Err(e) => {
            eprintln!("gatekeep: cannot bind {}: {}", admin_addr, e);
            std::process::exit(1);
        }
    };
    eprintln!("gatekeep: proxy on {}, admin on {}, clock {}", proxy_addr, admin_addr, if gk_core::clock::is_manual() { "manual" } else { "system" });
    let admin_task = tokio::spawn(async move { axum::serve(admin, stack::admin()).await });
    let served = axum::serve(proxy, stack::build().into_make_service_with_connect_info::<SocketAddr>()).await;
    if let Err(e) = served {
        eprintln!("gatekeep: proxy listener: {}", e);
    }
    let _ = admin_task.await;
}
