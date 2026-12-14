//! The configuration snapshot: one ArcSwap, read per request (H5).
use crate::config::{ConfigRows, RouteDef, UpstreamDef};
use arc_swap::ArcSwap;
use std::any::Any;
use std::collections::BTreeMap;
use std::sync::{Arc, OnceLock};

pub struct Snapshot {
    pub generation: u64,
    pub rows: ConfigRows,
    pub routes: Vec<RouteDef>,
    pub upstreams: BTreeMap<String, UpstreamDef>,
    /// Built by other crates (limiters, compiled policy), stored type-erased by name.
    pub parts: BTreeMap<&'static str, Arc<dyn Any + Send + Sync>>,
}

impl Snapshot {
    pub fn empty() -> Snapshot {
        Snapshot { generation: 0, rows: ConfigRows::default(), routes: vec![], upstreams: BTreeMap::new(), parts: BTreeMap::new() }
    }
    pub fn part<T: Any + Send + Sync>(&self, name: &str) -> Option<Arc<T>> {
        self.parts.get(name).and_then(|p| p.clone().downcast::<T>().ok())
    }
    pub fn route_for(&self, path: &str) -> Option<&RouteDef> {
        self.routes
            .iter()
            .filter(|r| prefix_matches(&r.prefix, path))
            .max_by_key(|r| r.prefix.len())
    }
}

/// `/t/{tenant}/orders` style prefixes match by segment; `{x}` matches any one segment.
pub fn prefix_matches(prefix: &str, path: &str) -> bool {
    let mut ps = prefix.trim_end_matches('/').split('/');
    let mut qs = path.split('/');
    loop {
        match (ps.next(), qs.next()) {
            (None, _) => return true,
            (Some(_), None) => return false,
            (Some(p), Some(q)) => {
                if p.starts_with('{') && p.ends_with('}') {
                    if q.is_empty() {
                        return false;
                    }
                } else if p != q {
                    return false;
                }
            }
        }
    }
}

pub fn capture(prefix: &str, path: &str, name: &str) -> Option<String> {
    let want = format!("{{{}}}", name);
    prefix.split('/').zip(path.split('/')).find(|(p, _)| *p == want).map(|(_, q)| q.to_string())
}

static CURRENT: OnceLock<ArcSwap<Snapshot>> = OnceLock::new();

fn cell() -> &'static ArcSwap<Snapshot> {
    CURRENT.get_or_init(|| ArcSwap::from_pointee(Snapshot::empty()))
}

pub fn current() -> Arc<Snapshot> {
    cell().load_full()
}

pub fn install(s: Snapshot) -> u64 {
    let g = s.generation;
    cell().store(Arc::new(s));
    g
}
