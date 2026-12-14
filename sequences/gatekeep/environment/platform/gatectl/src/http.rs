//! A small HTTP/1.1 client for the gateway's listeners on loopback (one request per connection).
use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

#[allow(dead_code)]
pub struct Reply {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

#[allow(dead_code)]
impl Reply {
    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }
    pub fn text(&self) -> String {
        String::from_utf8_lossy(&self.body).into_owned()
    }
    pub fn json(&self) -> Result<serde_json::Value, String> {
        serde_json::from_slice(&self.body).map_err(|e| format!("not JSON ({}): {}", e, self.text().chars().take(200).collect::<String>()))
    }
}

/// `url` is `http://host:port` and `target` the request target, sent as given.
pub fn request(url: &str, method: &str, target: &str, headers: &[(&str, &str)], body: Option<&[u8]>) -> Result<Reply, String> {
    let authority = url.strip_prefix("http://").ok_or_else(|| format!("{}: only http:// URLs", url))?.trim_end_matches('/');
    let mut stream = TcpStream::connect(authority).map_err(|e| format!("{}: {}", url, e))?;
    stream.set_read_timeout(Some(Duration::from_secs(60))).map_err(|e| e.to_string())?;
    let mut head = format!("{} {} HTTP/1.1\r\nHost: {}\r\nConnection: close\r\nUser-Agent: gatectl/{}\r\n", method, target, authority, crate::VERSION);
    for (k, v) in headers {
        head.push_str(&format!("{}: {}\r\n", k, v));
    }
    if let Some(b) = body {
        head.push_str(&format!("Content-Length: {}\r\n", b.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes()).map_err(|e| e.to_string())?;
    if let Some(b) = body {
        stream.write_all(b).map_err(|e| e.to_string())?;
    }
    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).map_err(|e| format!("{}: {}", url, e))?;
    parse(&raw)
}

fn parse(raw: &[u8]) -> Result<Reply, String> {
    let end = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or("malformed response")?;
    let head = String::from_utf8_lossy(&raw[..end]);
    let mut lines = head.split("\r\n");
    let status = lines.next().and_then(|l| l.split_whitespace().nth(1)).and_then(|s| s.parse().ok()).ok_or("malformed status line")?;
    let headers: Vec<(String, String)> = lines.filter_map(|l| l.split_once(':')).map(|(k, v)| (k.trim().to_string(), v.trim().to_string())).collect();
    let mut body = raw[end + 4..].to_vec();
    let chunked = headers.iter().any(|(k, v)| k.eq_ignore_ascii_case("transfer-encoding") && v.eq_ignore_ascii_case("chunked"));
    if chunked {
        body = dechunk(&body)?;
    }
    Ok(Reply { status, headers, body })
}

fn dechunk(mut data: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    loop {
        let line_end = data.windows(2).position(|w| w == b"\r\n").ok_or("malformed chunk")?;
        let size_text = String::from_utf8_lossy(&data[..line_end]);
        let size = usize::from_str_radix(size_text.split(';').next().unwrap_or("").trim(), 16).map_err(|_| "malformed chunk size")?;
        data = &data[line_end + 2..];
        if size == 0 {
            return Ok(out);
        }
        if data.len() < size + 2 {
            return Err("truncated chunk".into());
        }
        out.extend_from_slice(&data[..size]);
        data = &data[size + 2..];
    }
}

pub fn gateway_url() -> String {
    std::env::var("GK_GATEWAY_URL").ok().filter(|v| !v.is_empty()).unwrap_or_else(|| "http://127.0.0.1:8080".into())
}

pub fn admin_url() -> String {
    std::env::var("GK_ADMIN_URL").ok().filter(|v| !v.is_empty()).unwrap_or_else(|| "http://127.0.0.1:9901".into())
}

/// The admin token: GK_ADMIN_TOKEN, or the one `gatectl up` generated.
pub fn admin_token(repo: &std::path::Path) -> Result<String, String> {
    if let Some(t) = std::env::var("GK_ADMIN_TOKEN").ok().filter(|v| !v.is_empty()) {
        return Ok(t);
    }
    std::fs::read_to_string(crate::up::run_dir(repo).join("admin-token"))
        .map(|t| t.trim().to_string())
        .map_err(|_| "no admin token: set GK_ADMIN_TOKEN or start the gateway with `gatectl up`".to_string())
}

pub fn admin(repo: &std::path::Path, method: &str, target: &str, body: Option<&[u8]>) -> Result<Reply, String> {
    let token = admin_token(repo)?;
    let mut headers = vec![("X-GK-Admin-Token", token.as_str())];
    if body.is_some() {
        headers.push(("Content-Type", "application/json"));
    }
    request(&admin_url(), method, target, &headers, body)
}
