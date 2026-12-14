//! The slots, in gateway/stack.toml's order: trace, normalize, auth, tenant, limits, policy; the
//! proxy (proxy.rs) is the last. Each slot reads only the request extensions it requires.
pub mod auth;
pub mod limits;
pub mod normalize;
pub mod policy;
pub mod tenant;
pub mod trace;

use axum::body::Body;
use axum::response::Response;
use futures_util::future::BoxFuture;
use http::Request;
use std::convert::Infallible;

pub type Req = Request<Body>;
pub type SlotFuture = BoxFuture<'static, Result<Response, Infallible>>;

/// Take the ready service out of `slot`, leaving a clone (tower's usual pattern).
pub fn take<S: Clone>(slot: &mut S) -> S {
    let clone = slot.clone();
    std::mem::replace(slot, clone)
}

/// The boilerplate of a slot: a `Layer` and its `Service`, whose `call` runs `$body` with the
/// request and the inner service.
macro_rules! slot {
    ($layer:ident, $service:ident, |$req:ident, $inner:ident| $body:block) => {
        #[derive(Clone, Default)]
        pub struct $layer;

        impl<S> tower::Layer<S> for $layer {
            type Service = $service<S>;
            fn layer(&self, inner: S) -> $service<S> {
                $service { inner }
            }
        }

        #[derive(Clone)]
        pub struct $service<S> {
            inner: S,
        }

        impl<S> tower::Service<$crate::layers::Req> for $service<S>
        where
            S: tower::Service<$crate::layers::Req, Response = axum::response::Response, Error = std::convert::Infallible>
                + Clone
                + Send
                + 'static,
            S::Future: Send + 'static,
        {
            type Response = axum::response::Response;
            type Error = std::convert::Infallible;
            type Future = $crate::layers::SlotFuture;

            fn poll_ready(&mut self, cx: &mut std::task::Context<'_>) -> std::task::Poll<Result<(), std::convert::Infallible>> {
                self.inner.poll_ready(cx)
            }

            #[allow(unused_mut)]
            fn call(&mut self, mut $req: $crate::layers::Req) -> $crate::layers::SlotFuture {
                let mut $inner = $crate::layers::take(&mut self.inner);
                Box::pin(async move { $body })
            }
        }
    };
}
pub(crate) use slot;
