//! gatekeep: the gateway. Proxy listener 127.0.0.1:8080, admin listener 127.0.0.1:9901.
mod admin;
mod layers;
mod listen;
mod local;
mod proxy;
mod router;
mod stack;

use std::net::SocketAddr;

#[tokio::main]
async fn main() {
    gk_core::clock::init_from_env();
    let root = std::env::var("GK_ROOT").unwrap_or_else(|_| ".".into());
    if let Ok(t) = std::fs::read_to_string(format!("{}/errors/taxonomy.toml", root)) {
        if let Err(e) = gk_core::error::install_taxonomy(&t) {
            eprintln!("taxonomy: {}", e);
        }
    }
    if let Ok(t) = std::fs::read_to_string(format!("{}/gateway/metrics.toml", root)) {
        let _ = gk_core::metrics::declare_from(&t);
    }
    let (atx, arx) = tokio::sync::mpsc::unbounded_channel();
    gk_core::audit::install(atx);
    tokio::spawn(listen::audit_writer(arx));
    if let Err(e) = listen::rebuild().await {
        eprintln!("initial snapshot: {}", e);
    }
    tokio::spawn(listen::run_listener());
    let proxy_addr: SocketAddr = std::env::var("GK_PROXY_ADDR").unwrap_or_else(|_| "127.0.0.1:8080".into()).parse().unwrap_or(([127, 0, 0, 1], 8080).into());
    let admin_addr: SocketAddr = std::env::var("GK_ADMIN_ADDR").unwrap_or_else(|_| "127.0.0.1:9901".into()).parse().unwrap_or(([127, 0, 0, 1], 9901).into());
    let app = stack::build();
    let admin = stack::admin();
    let Ok(pl) = tokio::net::TcpListener::bind(proxy_addr).await else {
        eprintln!("cannot bind {}", proxy_addr);
        return;
    };
    let Ok(al) = tokio::net::TcpListener::bind(admin_addr).await else {
        eprintln!("cannot bind {}", admin_addr);
        return;
    };
    let a = tokio::spawn(async move { axum::serve(al, admin).await });
    let p = axum::serve(pl, app.into_make_service_with_connect_info::<SocketAddr>());
    let _ = p.await;
    let _ = a.await;
}
