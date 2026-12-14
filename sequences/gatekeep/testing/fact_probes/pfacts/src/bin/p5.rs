//! P5: http::Uri and hyper keep the request path exactly as sent, on the server side (what a
//! handler sees) and on the client side (what an upstream receives).
use axum::body::Body;
use axum::extract::Request;
use axum::Router;
use hyper_util::client::legacy::connect::HttpConnector;
use hyper_util::client::legacy::Client;
use hyper_util::rt::TokioExecutor;
use std::sync::{Arc, Mutex};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

const TARGETS: &[&str] = &[
    "/t/t-acme/orders/..%2F..%2Ft-birch/orders/9",
    "/t/t-acme/orders/%2e%2e/%2e%2e/t-birch/orders/9",
    "//t//t-acme///orders/1",
    "/t/t-acme/./orders/x/../1",
    "/t/t-acme/orders/..%5C..%5Ct-birch/orders/9",
    "/legacy/reports/Q3%2F2026?tenant=t-acme&x=%2F",
    "/t/t-acme/orders/a%20b?x=%2F&y=1",
];

#[tokio::main]
async fn main() {
    // Server side: an axum app that records the request target it was given.
    let seen: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let s2 = seen.clone();
    let app = Router::new().fallback(move |req: Request| {
        let s2 = s2.clone();
        async move {
            s2.lock().unwrap().push(req.uri().path_and_query().map(|p| p.as_str().to_string()).unwrap_or_default());
            "ok"
        }
    });
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await });
    for t in TARGETS {
        let mut s = tokio::net::TcpStream::connect(addr).await.unwrap();
        s.write_all(format!("GET {} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n", t).as_bytes()).await.unwrap();
        let mut buf = Vec::new();
        s.read_to_end(&mut buf).await.unwrap();
    }
    let server_ok = *seen.lock().unwrap() == TARGETS.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    for (sent, got) in TARGETS.iter().zip(seen.lock().unwrap().iter()) {
        println!("server: sent {:52} handler saw {}", sent, got);
    }
    // Client side: hyper-util's client sends a Uri built from a string; a raw listener records the
    // request line.
    let raw = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let raddr = raw.local_addr().unwrap();
    let lines: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let l2 = lines.clone();
    tokio::spawn(async move {
        loop {
            let (mut s, _) = raw.accept().await.unwrap();
            let l2 = l2.clone();
            tokio::spawn(async move {
                let mut buf = vec![0u8; 4096];
                let n = s.read(&mut buf).await.unwrap_or(0);
                let text = String::from_utf8_lossy(&buf[..n]).to_string();
                l2.lock().unwrap().push(text.lines().next().unwrap_or("").to_string());
                let _ = s.write_all(b"HTTP/1.1 200 OK\r\ncontent-length: 0\r\nconnection: close\r\n\r\n").await;
            });
        }
    });
    let client: Client<HttpConnector, Body> = Client::builder(TokioExecutor::new()).build(HttpConnector::new());
    for t in TARGETS {
        let uri: http::Uri = format!("http://{}{}", raddr, t).parse().unwrap();
        let req = http::Request::get(uri).body(Body::empty()).unwrap();
        let _ = client.request(req).await;
    }
    let want: Vec<String> = TARGETS.iter().map(|t| format!("GET {} HTTP/1.1", t)).collect();
    let got = lines.lock().unwrap().clone();
    for (w, g) in want.iter().zip(got.iter()) {
        println!("client: uri {:52} request line {}", w, g);
    }
    let client_ok = got == want;
    let holds = server_ok && client_ok;
    println!("server side unchanged = {}, client side unchanged = {}", server_ok, client_ok);
    println!("P5 {}", if holds { "holds" } else { "does not hold" });
    std::process::exit(if holds { 0 } else { 1 });
}
