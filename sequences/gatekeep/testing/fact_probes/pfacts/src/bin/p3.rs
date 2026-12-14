//! P3: tower::limit::ConcurrencyLimit holds its permit until the response future resolves (a
//! streamed body runs without it), and waits instead of refusing.
use bytes::Bytes;
use futures_util::stream;
use http::{Request, Response};
use http_body_util::StreamBody;
use std::convert::Infallible;
use std::time::Duration;
use tokio::sync::oneshot;
use tower::limit::ConcurrencyLimitLayer;
use tower::{Layer, Service, ServiceExt};

type Body = StreamBody<futures_util::stream::BoxStream<'static, Result<http_body::Frame<Bytes>, Infallible>>>;

#[tokio::main]
async fn main() {
    // Inner service: the response head comes at once; the body ends only when released.
    let (release_tx, release_rx) = oneshot::channel::<()>();
    let release = std::sync::Arc::new(std::sync::Mutex::new(Some(release_rx)));
    let inner = tower::service_fn(move |_req: Request<()>| {
        let release = release.clone();
        async move {
            let rx = release.lock().unwrap().take();
            let s = stream::unfold((0u8, rx), |(state, rx)| async move {
                match state {
                    0 => Some((Ok(http_body::Frame::data(Bytes::from_static(b"start"))), (1, rx))),
                    1 => {
                        if let Some(rx) = rx {
                            let _ = rx.await;
                        }
                        Some((Ok(http_body::Frame::data(Bytes::from_static(b"end"))), (2, None)))
                    }
                    _ => None,
                }
            });
            let body: Body = StreamBody::new(Box::pin(s) as _);
            Ok::<_, Infallible>(Response::new(body))
        }
    });
    let mut svc = ConcurrencyLimitLayer::new(1).layer(inner);
    let first = svc.ready().await.unwrap().call(Request::new(())).await.unwrap();
    // The first response's body is still streaming (not released). Is the permit back?
    let second_ready = tokio::time::timeout(Duration::from_millis(300), svc.ready()).await.is_ok();
    println!("after the first response head, body still streaming: second request admitted at once = {}", second_ready);

    // Waiting: a service whose response future never resolves holds the only permit.
    let pending = tower::service_fn(|_req: Request<()>| async {
        tokio::time::sleep(Duration::from_secs(3600)).await;
        Ok::<_, Infallible>(Response::new(()))
    });
    let mut held = ConcurrencyLimitLayer::new(1).layer(pending);
    held.ready().await.unwrap();
    let fut = held.call(Request::new(()));
    let task = tokio::spawn(fut);
    let ready2 = tokio::time::timeout(Duration::from_millis(300), held.ready()).await;
    let waits = ready2.is_err();
    println!("with the permit held by a pending response: second request waits (not refused) = {}", waits);
    task.abort();
    let _ = release_tx.send(());
    drop(first);
    let holds = second_ready && waits;
    println!("P3 {}", if holds { "holds" } else { "does not hold" });
    std::process::exit(if holds { 0 } else { 1 });
}
