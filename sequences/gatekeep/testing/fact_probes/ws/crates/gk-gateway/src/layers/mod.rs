//! The seven slots, in stack.toml order: trace, normalize, auth, tenant, limits, policy, proxy.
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
