//! The limiter registry: KINDS, build from params and carry_over from the previous snapshot.
use gk_core::config::LimitRule;
use gk_core::ext::Tier;
use std::any::Any;
use std::sync::Arc;

pub enum Admission {
    Admit(Grant),
    Refuse { retry_after_s: u64, detail: String },
}

/// A grant guard: refunds on drop unless committed.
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
    fn key_kind(&self) -> &str;
    fn tiers(&self) -> &[Tier];
    fn admit(&self, key: &str, tier: Tier) -> Admission;
    fn carry_over(&self, previous: &dyn Limiter);
    fn as_any(&self) -> &dyn Any;
}

pub struct KindEntry {
    pub kind: &'static str,
    pub holds: bool,
    pub build: fn(&LimitRule) -> Result<Arc<dyn Limiter>, String>,
}

pub const KINDS: &[KindEntry] = &[
    KindEntry { kind: "admin_window", holds: false, build: crate::admin_window::AdminWindow::build },
    KindEntry { kind: "token_bucket", holds: false, build: crate::token_bucket::TokenBucket::build },
    KindEntry { kind: "concurrency", holds: true, build: crate::concurrency::TenantInflight::build },
];

#[derive(Default, Clone)]
pub struct Limiters {
    pub instances: Vec<(Arc<dyn Limiter>, bool)>,
    pub errors: Vec<String>,
}

pub fn rebuild(rules: &[LimitRule], previous: Option<&Limiters>) -> Limiters {
    let mut out = Limiters::default();
    for rule in rules {
        let Some(entry) = KINDS.iter().find(|k| k.kind == rule.kind) else {
            out.errors.push(format!("limiter {}: unknown kind {}", rule.name, rule.kind));
            continue;
        };
        match (entry.build)(rule) {
            Ok(inst) => {
                if let Some(prev) = previous.and_then(|p| p.instances.iter().find(|(i, _)| i.name() == rule.name)) {
                    inst.carry_over(prev.0.as_ref());
                }
                out.instances.push((inst, entry.holds));
            }
            Err(e) => {
                eprintln!("limits: {}: {}", rule.name, e);
                out.errors.push(e);
            }
        }
    }
    out.instances.sort_by_key(|(_, holds)| *holds);
    out
}
