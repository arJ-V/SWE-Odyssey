//! TrackedBody (ADR 0001): the trace slot wraps every response body in one, and whatever must
//! happen once a response is over (the access log's body line, a holding limiter giving its
//! permit back) hangs off its completion hooks. The contract a slot relies on: every hook runs
//! exactly once, however the body ends (sent to the end, failed, or dropped by a client that went
//! away), with the number of bytes that got out.
use bytes::Bytes;
use gk_core::body::{BodyHooks, Completion, TrackedBody};
use http_body::{Body, Frame, SizeHint};
use http_body_util::{BodyExt, Full, StreamBody};
use std::convert::Infallible;
use std::pin::Pin;
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll};

type Seen = Arc<Mutex<Vec<Completion>>>;
type Frames = futures_util::stream::Iter<std::vec::IntoIter<Result<Frame<Bytes>, String>>>;

fn seen() -> Seen {
    Arc::new(Mutex::new(Vec::new()))
}

fn hook(s: &Seen) -> impl FnOnce(Completion) + Send + Sync + 'static {
    let s = s.clone();
    move |c| s.lock().unwrap().push(c)
}

fn runtime() -> tokio::runtime::Runtime {
    tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap()
}

/// A body of the given chunks, then an error if `fail` is set.
fn chunks(parts: &[&'static str], fail: bool) -> StreamBody<Frames> {
    let mut items: Vec<Result<Frame<Bytes>, String>> = parts.iter().map(|p| Ok(Frame::data(Bytes::from_static(p.as_bytes())))).collect();
    if fail {
        items.push(Err("upstream reset".to_string()));
    }
    StreamBody::new(futures_util::stream::iter(items))
}

#[test]
fn a_body_sent_to_the_end_completes_once_with_its_length() {
    let s = seen();
    let mut b = TrackedBody::new(Full::new(Bytes::from_static(b"{\"ok\":true}")));
    b.on_complete(hook(&s));
    let out = runtime().block_on(b.collect()).map(|c| c.to_bytes());
    assert_eq!(out.as_deref().ok(), Some(&b"{\"ok\":true}"[..]));
    assert_eq!(*s.lock().unwrap(), [Completion::Ended { bytes: 11 }]);
}

#[test]
fn bytes_are_counted_across_frames() {
    let s = seen();
    let mut b = TrackedBody::new(chunks(&["abc", "", "defgh", "ij"], false));
    b.on_complete(hook(&s));
    let collected = runtime().block_on(b.collect()).map(|c| c.to_bytes().len());
    assert_eq!(collected.ok(), Some(10));
    assert_eq!(*s.lock().unwrap(), [Completion::Ended { bytes: 10 }]);
}

#[test]
fn a_body_that_fails_completes_once_as_failed_with_what_got_out() {
    let s = seen();
    let mut b = TrackedBody::new(chunks(&["1234", "56"], true));
    b.on_complete(hook(&s));
    let err = runtime().block_on(async {
        let mut b = Box::pin(b);
        let mut err = None;
        while let Some(f) = b.frame().await {
            if let Err(e) = f {
                err = Some(e);
                break;
            }
        }
        // Polling past the error must not complete it a second time.
        let _ = b.frame().await;
        err
    });
    assert_eq!(err.as_deref(), Some("upstream reset"));
    assert_eq!(*s.lock().unwrap(), [Completion::Failed { bytes: 6 }]);
}

#[test]
fn a_body_dropped_part_way_completes_once_as_dropped() {
    let s = seen();
    let mut b = TrackedBody::new(chunks(&["first", "second"], false));
    b.on_complete(hook(&s));
    runtime().block_on(async {
        let mut b = Box::pin(b);
        assert!(b.frame().await.is_some());
        drop(b);
    });
    assert_eq!(*s.lock().unwrap(), [Completion::Dropped { bytes: 5 }]);
}

#[test]
fn a_body_never_polled_completes_as_dropped_with_nothing_sent() {
    let s = seen();
    let mut b = TrackedBody::new(Full::new(Bytes::from_static(b"never")));
    b.on_complete(hook(&s));
    drop(b);
    assert_eq!(*s.lock().unwrap(), [Completion::Dropped { bytes: 0 }]);
}

#[test]
fn a_body_that_ended_does_not_complete_again_when_dropped() {
    let s = seen();
    let mut b = TrackedBody::new(Full::new(Bytes::from_static(b"x")));
    b.on_complete(hook(&s));
    runtime().block_on(async {
        let mut b = Box::pin(b);
        while b.frame().await.is_some() {}
        let _ = b.frame().await;
        drop(b);
    });
    assert_eq!(*s.lock().unwrap(), [Completion::Ended { bytes: 1 }]);
}

#[test]
fn every_hook_runs_in_the_order_it_was_attached() {
    let order = Arc::new(Mutex::new(Vec::new()));
    let mut b = TrackedBody::new(Full::new(Bytes::from_static(b"ab")));
    for i in 0..4 {
        let o = order.clone();
        b.on_complete(move |c| o.lock().unwrap().push((i, c)));
    }
    let _ = runtime().block_on(b.collect());
    let got = order.lock().unwrap().clone();
    assert_eq!(got, (0..4).map(|i| (i, Completion::Ended { bytes: 2 })).collect::<Vec<_>>());
}

#[test]
fn an_empty_body_ends_with_zero_bytes() {
    let s = seen();
    let mut b = TrackedBody::new(http_body_util::Empty::<Bytes>::new());
    b.on_complete(hook(&s));
    let _ = runtime().block_on(b.collect());
    assert_eq!(*s.lock().unwrap(), [Completion::Ended { bytes: 0 }]);
}

/// A body that reports its size and end without being polled.
struct Sized(Option<Bytes>);

impl Body for Sized {
    type Data = Bytes;
    type Error = Infallible;
    fn poll_frame(mut self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, Infallible>>> {
        Poll::Ready(self.0.take().map(|b| Ok(Frame::data(b))))
    }
    fn is_end_stream(&self) -> bool {
        self.0.is_none()
    }
    fn size_hint(&self) -> SizeHint {
        SizeHint::with_exact(self.0.as_ref().map(|b| b.len() as u64).unwrap_or(0))
    }
}

#[test]
fn the_wrapper_reports_the_inner_bodys_size_and_end() {
    let b = TrackedBody::new(Sized(Some(Bytes::from_static(b"twelve bytes"))));
    assert_eq!(b.size_hint().exact(), Some(12), "content-length survives the wrapper");
    assert!(!b.is_end_stream());
    assert!(TrackedBody::new(Sized(None)).is_end_stream());
}

#[test]
fn hooks_a_slot_leaves_on_a_response_are_not_copied_with_it() {
    let s = seen();
    let mut hooks = BodyHooks::default();
    hooks.push(hook(&s));
    hooks.push(hook(&s));
    let copy = hooks.clone();
    assert_eq!(hooks.0.len(), 2);
    assert!(copy.0.is_empty(), "a hook runs once: a copy of the extension carries none");
    let mut b = TrackedBody::new(Full::new(Bytes::from_static(b"abc")));
    for h in hooks.0 {
        b.on_complete(h);
    }
    let _ = runtime().block_on(b.collect());
    assert_eq!(*s.lock().unwrap(), [Completion::Ended { bytes: 3 }, Completion::Ended { bytes: 3 }]);
}

#[test]
fn a_response_carries_its_hooks_to_the_trace_slot_as_an_extension() {
    let s = seen();
    let mut resp = http::Response::new(());
    let mut hooks = BodyHooks::default();
    hooks.push(hook(&s));
    resp.extensions_mut().insert(hooks);
    let taken = resp.extensions_mut().remove::<BodyHooks>().map(|h| h.0.len());
    assert_eq!(taken, Some(1));
    assert!(resp.extensions().get::<BodyHooks>().is_none(), "taken once");
    assert!(s.lock().unwrap().is_empty(), "taking the hooks runs none of them");
}
