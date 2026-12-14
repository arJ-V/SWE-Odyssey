use super::{take, Req, SlotFuture};
use axum::body::Body;
use axum::response::Response;
use gk_core::body::TrackedBody;
use gk_core::error::{render, ErrorReport};
use gk_core::ext::{ClientAddr, TraceCtx};
use std::convert::Infallible;
use std::sync::atomic::{AtomicU64, Ordering};
use std::task::{Context, Poll};
use tower::{Layer, Service};

static SEQ: AtomicU64 = AtomicU64::new(1);

#[derive(Clone, Default)]
pub struct TraceLayer;

impl<S> Layer<S> for TraceLayer {
    type Service = Trace<S>;
    fn layer(&self, inner: S) -> Trace<S> {
        Trace { inner }
    }
}

#[derive(Clone)]
pub struct Trace<S> {
    inner: S,
}

impl<S> Service<Req> for Trace<S>
where
    S: Service<Req, Response = Response, Error = Infallible> + Clone + Send + 'static,
    S::Future: Send + 'static,
{
    type Response = Response;
    type Error = Infallible;
    type Future = SlotFuture;

    fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), Infallible>> {
        self.inner.poll_ready(cx)
    }

    fn call(&mut self, mut req: Req) -> SlotFuture {
        let mut inner = take(&mut self.inner);
        Box::pin(async move {
            let correlation_id = format!("gk-{:016x}", SEQ.fetch_add(1, Ordering::Relaxed));
            req.extensions_mut().insert(TraceCtx { correlation_id: correlation_id.clone(), started: gk_core::clock::real() });
            if req.extensions().get::<ClientAddr>().is_none() {
                if let Some(ci) = req.extensions().get::<axum::extract::ConnectInfo<std::net::SocketAddr>>() {
                    let addr = ci.0;
                    req.extensions_mut().insert(ClientAddr(addr));
                }
            }
            let resp = inner.call(req).await?;
            let (mut parts, body) = resp.into_parts();
            if let Some(ErrorReport(err)) = parts.extensions.remove::<ErrorReport>() {
                let mut rendered = render(&err, &correlation_id);
                rendered.headers_mut().insert("x-gk-correlation", correlation_id.parse().unwrap_or(http::HeaderValue::from_static("invalid")));
                return Ok(rendered);
            }
            let mut tracked = TrackedBody::new(body);
            if let Some(hooks) = parts.extensions.remove::<crate::proxy::CompletionHooks>() {
                for h in hooks.0 {
                    tracked.on_complete(h);
                }
            }
            parts.headers.insert("x-gk-correlation", correlation_id.parse().unwrap_or(http::HeaderValue::from_static("invalid")));
            Ok(Response::from_parts(parts, Body::new(tracked)))
        })
    }
}
