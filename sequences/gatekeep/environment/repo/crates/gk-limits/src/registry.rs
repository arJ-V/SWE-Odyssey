//! The limiter registry (ADR 0005). A limiter kind implements `Limiter` and has an entry in
//! `KINDS`, which says whether it holds something while a request is in flight. Instances are
//! listed in gateway/limits.toml. Every snapshot rebuild builds every listed instance again
//! (`build` validates its parameters) and hands it the instance of the same name from the
//! previous snapshot (`carry_over`).
use gk_core::config::LimitRule;
use gk_core::error::AppError;
use gk_core::ext::Tier;
use std::any::Any;
use std::sync::Arc;

/// What `admit` returns: a grant, or a refusal the limits slot audits and answers.
pub enum Admission {
    Admit(Grant),
    Refuse(Refusal),
}

pub struct Refusal {
    pub error: AppError,
    pub retry_after_s: Option<u64>,
    /// For the audit entry's `detail` (shown to the tenant) and `internal` (operators).
    pub detail: String,
    pub internal: String,
}

/// A grant guard. Dropped without `commit`, it gives back what `admit` took (its refund); a
/// committed grant keeps it. A holding kind's grant carries what it holds (a permit), which
/// `commit` hands to the caller.
pub struct Grant {
    refund: Option<Box<dyn FnOnce() + Send + Sync>>,
    hold: Option<Box<dyn Any + Send + Sync>>,
}

impl Grant {
    pub fn new(refund: impl FnOnce() + Send + Sync + 'static) -> Grant {
        Grant { refund: Some(Box::new(refund)), hold: None }
    }
    pub fn holding(hold: impl Any + Send + Sync) -> Grant {
        Grant { refund: None, hold: Some(Box::new(hold)) }
    }
    pub fn none() -> Grant {
        Grant { refund: None, hold: None }
    }
    pub fn commit(mut self) -> Option<Box<dyn Any + Send + Sync>> {
        self.refund = None;
        self.hold.take()
    }
}

impl Drop for Grant {
    fn drop(&mut self) {
        if let Some(f) = self.refund.take() {
            f();
        }
    }
}

pub trait Limiter: Send + Sync {
    fn name(&self) -> &str;
    fn kind(&self) -> &'static str;
    /// The key kind (key.rs, `KEY_KINDS`) this instance counts by.
    fn key_kind(&self) -> &str;
    fn tiers(&self) -> &[Tier];
    fn admit(&self, key: &str, tier: Tier) -> Admission;
    /// Take over what the previous snapshot's instance of the same name holds.
    fn carry_over(&self, previous: &dyn Limiter);
    fn as_any(&self) -> &dyn Any;
}

pub struct KindEntry {
    pub kind: &'static str,
    pub holds: bool,
    pub build: fn(&LimitRule) -> Result<Arc<dyn Limiter>, String>,
}

pub const KINDS: &[KindEntry] = &[KindEntry { kind: "admin_window", holds: false, build: crate::admin_window::AdminWindow::build }];

pub struct Instance {
    pub limiter: Arc<dyn Limiter>,
    pub holds: bool,
}

/// The limiter instances of one snapshot, in the order the limits slot runs them: limits.toml's
/// order, counting kinds before holding kinds.
#[derive(Default)]
pub struct Limiters {
    pub instances: Vec<Instance>,
}

pub fn rebuild(rules: &[LimitRule], previous: Option<&Limiters>) -> Limiters {
    let mut out = Limiters::default();
    for rule in rules {
        let Some(entry) = KINDS.iter().find(|k| k.kind == rule.kind) else {
            eprintln!("limits: {}: no limiter kind \"{}\"", rule.name, rule.kind);
            continue;
        };
        match (entry.build)(rule) {
            Ok(limiter) => {
                let before = previous.and_then(|p| p.instances.iter().find(|i| i.limiter.name() == rule.name && i.limiter.kind() == entry.kind));
                if let Some(before) = before {
                    limiter.carry_over(before.limiter.as_ref());
                }
                out.instances.push(Instance { limiter, holds: entry.holds });
            }
            Err(e) => eprintln!("limits: {}: {}", rule.name, e),
        }
    }
    out.instances.sort_by_key(|i| i.holds);
    out
}
