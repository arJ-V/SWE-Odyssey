//! token_bucket: per-tier rate and burst; buckets carried over across deploys.
use crate::registry::{Admission, Grant, Limiter};
use crate::state::{shared, Shared};
use gk_core::clock::{self, Millis};
use gk_core::config::LimitRule;
use gk_core::ext::Tier;
use serde::Deserialize;
use std::any::Any;
use std::collections::BTreeMap;
use std::sync::{Arc, RwLock};

#[derive(Deserialize, Clone, Copy)]
struct TierParams {
    per_minute: u32,
    burst: u32,
}

#[derive(Clone, Copy)]
struct Bucket {
    level: f64,
    at: Millis,
}

pub struct TokenBucket {
    name: String,
    key: String,
    tiers: Vec<Tier>,
    params: BTreeMap<String, TierParams>,
    buckets: RwLock<Shared<Bucket>>,
}

impl TokenBucket {
    pub fn build(rule: &LimitRule) -> Result<Arc<dyn Limiter>, String> {
        let params: BTreeMap<String, TierParams> = serde_json::from_value(rule.params.clone()).map_err(|e| format!("params: {}", e))?;
        for t in &rule.tiers {
            let p = params.get(t.as_str()).ok_or_else(|| format!("no params for tier {}", t.as_str()))?;
            if p.per_minute == 0 || p.burst == 0 {
                return Err(format!("tier {}: per_minute and burst must be positive", t.as_str()));
            }
        }
        Ok(Arc::new(TokenBucket { name: rule.name.clone(), key: rule.key.clone(), tiers: rule.tiers.clone(), params, buckets: RwLock::new(shared()) }))
    }
}

impl Limiter for TokenBucket {
    fn name(&self) -> &str {
        &self.name
    }
    fn kind(&self) -> &'static str {
        "token_bucket"
    }
    fn key_kind(&self) -> &str {
        &self.key
    }
    fn tiers(&self) -> &[Tier] {
        &self.tiers
    }
    fn admit(&self, key: &str, tier: Tier) -> Admission {
        let Some(p) = self.params.get(tier.as_str()).copied() else {
            return Admission::Admit(Grant::none());
        };
        let rate_per_ms = p.per_minute as f64 / 60_000.0;
        let now = clock::now();
        let map = match self.buckets.read() {
            Ok(m) => m.clone(),
            Err(_) => return Admission::Admit(Grant::none()),
        };
        let k = format!("{}|{}", tier.as_str(), key);
        let mut b = map.entry(k.clone()).or_insert(Bucket { level: p.burst as f64, at: now });
        let refill = (now.0 - b.at.0).max(0) as f64 * rate_per_ms;
        b.level = (b.level + refill).min(p.burst as f64);
        b.at = now;
        if b.level < 1.0 {
            let wait_ms = ((1.0 - b.level) / rate_per_ms).ceil() as u64;
            return Admission::Refuse { retry_after_s: wait_ms.div_ceil(1000).max(1), detail: format!("rate limit {} ({})", self.name, tier.as_str()) };
        }
        b.level -= 1.0;
        drop(b);
        let map2 = map.clone();
        Admission::Admit(Grant::new(move || {
            if let Some(mut b) = map2.get_mut(&k) {
                b.level += 1.0;
            }
        }))
    }
    fn carry_over(&self, previous: &dyn Limiter) {
        if let Some(prev) = previous.as_any().downcast_ref::<TokenBucket>() {
            if let (Ok(mut mine), Ok(theirs)) = (self.buckets.write(), prev.buckets.read()) {
                *mine = theirs.clone();
            }
        }
    }
    fn as_any(&self) -> &dyn Any {
        self
    }
}
