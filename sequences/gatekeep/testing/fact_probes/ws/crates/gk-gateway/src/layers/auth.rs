use super::{take, Req, SlotFuture};
use axum::response::{IntoResponse, Response};
use gk_auth::{apikey, basic, token, Principal};
use gk_core::error::AppError;
use gk_core::ext::{AuthKind, RouteMatch};
use gk_core::snapshot;
use std::convert::Infallible;
use std::task::{Context, Poll};
use tower::{Layer, Service};

#[derive(Clone, Default)]
pub struct AuthLayer;

impl<S> Layer<S> for AuthLayer {
    type Service = Auth<S>;
    fn layer(&self, inner: S) -> Auth<S> {
        Auth { inner }
    }
}

#[derive(Clone)]
pub struct Auth<S> {
    inner: S,
}

fn authenticate(req: &Req, route: Option<&RouteMatch>) -> Result<Principal, AppError> {
    let snap = snapshot::current();
    let header = req.headers().get(http::header::AUTHORIZATION).and_then(|h| h.to_str().ok()).unwrap_or("");
    let allowed = route.map(|r| r.auth.clone()).unwrap_or_else(|| vec![AuthKind::Token]);
    if allowed.is_empty() {
        return Ok(Principal::Anonymous);
    }
    if let Some(t) = header.strip_prefix("Bearer ") {
        if t.starts_with("gk1.") && allowed.contains(&AuthKind::Token) {
            return token::verify(&snap, t).map(Principal::Token);
        }
        if allowed.contains(&AuthKind::Key) {
            let hit = apikey::lookup(&snap, t)?;
            return Ok(Principal::Key { tenant: hit.tenant, name: hit.name, scopes: hit.scopes });
        }
        return Err(AppError::new("token_invalid", "auth"));
    }
    if let Some(b) = header.strip_prefix("Basic ") {
        if allowed.contains(&AuthKind::Basic) || snap.rows.routes.is_empty() {
            let hit = basic::check(&snap, b)?;
            return Ok(Principal::Basic { tenant: hit.tenant, user: hit.user, scopes: hit.scopes });
        }
    }
    if route.is_none() {
        // Local routes (/healthz, the child endpoint) check their own credentials.
        return Ok(Principal::Anonymous);
    }
    Err(AppError::new("token_required", "auth"))
}

impl<S> Service<Req> for Auth<S>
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
            let route = req.extensions().get::<RouteMatch>().cloned();
            match authenticate(&req, route.as_ref()) {
                Ok(p) => {
                    req.extensions_mut().insert(p);
                    inner.call(req).await
                }
                Err(e) => Ok(e.into_response()),
            }
        })
    }
}
