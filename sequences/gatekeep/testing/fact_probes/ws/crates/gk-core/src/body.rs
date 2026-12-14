//! TrackedBody: every response body, with completion hooks that run once when the body ends or is
//! dropped (H1).
use bytes::Bytes;
use http_body::{Body, Frame, SizeHint};
use pin_project_lite::pin_project;
use std::pin::Pin;
use std::task::{Context, Poll};

pub type Hook = Box<dyn FnOnce(Completion) + Send + Sync + 'static>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Completion {
    Ended { bytes: u64 },
    Dropped { bytes: u64 },
    Failed { bytes: u64 },
}

pin_project! {
    pub struct TrackedBody<B> {
        #[pin]
        inner: B,
        bytes: u64,
        hooks: Vec<Hook>,
        done: bool,
    }

    impl<B> PinnedDrop for TrackedBody<B> {
        fn drop(this: Pin<&mut Self>) {
            let this = this.project();
            if !*this.done {
                *this.done = true;
                let bytes = *this.bytes;
                for hook in this.hooks.drain(..) {
                    hook(Completion::Dropped { bytes });
                }
            }
        }
    }
}

impl<B> TrackedBody<B> {
    pub fn new(inner: B) -> Self {
        TrackedBody { inner, bytes: 0, hooks: Vec::new(), done: false }
    }
    pub fn on_complete(&mut self, hook: impl FnOnce(Completion) + Send + Sync + 'static) {
        self.hooks.push(Box::new(hook));
    }
}

impl<B> Body for TrackedBody<B>
where
    B: Body<Data = Bytes>,
    B::Error: std::fmt::Display,
{
    type Data = Bytes;
    type Error = B::Error;

    fn poll_frame(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, Self::Error>>> {
        let this = self.project();
        match this.inner.poll_frame(cx) {
            Poll::Ready(Some(Ok(frame))) => {
                if let Some(data) = frame.data_ref() {
                    *this.bytes += data.len() as u64;
                }
                Poll::Ready(Some(Ok(frame)))
            }
            Poll::Ready(Some(Err(e))) => {
                if !*this.done {
                    *this.done = true;
                    let bytes = *this.bytes;
                    for hook in this.hooks.drain(..) {
                        hook(Completion::Failed { bytes });
                    }
                }
                Poll::Ready(Some(Err(e)))
            }
            Poll::Ready(None) => {
                if !*this.done {
                    *this.done = true;
                    let bytes = *this.bytes;
                    for hook in this.hooks.drain(..) {
                        hook(Completion::Ended { bytes });
                    }
                }
                Poll::Ready(None)
            }
            Poll::Pending => Poll::Pending,
        }
    }

    fn is_end_stream(&self) -> bool {
        self.inner.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.inner.size_hint()
    }
}
