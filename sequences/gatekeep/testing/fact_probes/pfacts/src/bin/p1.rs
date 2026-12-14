//! P1: Axum's `Router::layer` wraps only the routes and fallback present when it is called.
use axum::body::Body;
use axum::response::Response;
use axum::routing::get;
use axum::Router;
use http::Request;
use tower::ServiceExt;

fn mark(mut r: Response) -> Response {
    r.headers_mut().insert("x-layer", http::HeaderValue::from_static("1"));
    r
}

async fn layered(app: Router, path: &str) -> bool {
    let resp = app.oneshot(Request::get(path).body(Body::empty()).unwrap()).await.unwrap();
    resp.headers().contains_key("x-layer")
}

#[tokio::main]
async fn main() {
    let layer = tower::util::MapResponseLayer::new(mark);
    // A route before the layer, one after; the fallback before the layer.
    let app = Router::new().route("/before", get(|| async { "b" })).fallback(|| async { "fallback-before" }).layer(layer.clone()).route("/after", get(|| async { "a" }));
    let before = layered(app.clone(), "/before").await;
    let after = layered(app.clone(), "/after").await;
    let fb_before = layered(app.clone(), "/nowhere").await;
    // The fallback set after the layer.
    let app2 = Router::new().route("/before", get(|| async { "b" })).layer(layer).fallback(|| async { "fallback-after" });
    let fb_after = layered(app2, "/nowhere").await;
    println!("route added before layer: layered={}", before);
    println!("route added after layer: layered={}", after);
    println!("fallback set before layer: layered={}", fb_before);
    println!("fallback set after layer: layered={}", fb_after);
    let holds = before && !after && fb_before && !fb_after;
    println!("P1 {}", if holds { "holds" } else { "does not hold" });
    std::process::exit(if holds { 0 } else { 1 });
}
