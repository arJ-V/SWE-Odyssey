//! The configuration snapshot (H5, ADR 0001): one `ArcSwap`, rebuilt from the database at start,
//! on `NOTIFY gk_config` and on `POST /admin/reload`. Slots read it per request with `current()`;
//! nothing captures a snapshot value when the stack is built.
use crate::config::{ConfigRows, RouteDef, UpstreamDef};
use arc_swap::ArcSwap;
use std::any::Any;
use std::collections::BTreeMap;
use std::sync::{Arc, OnceLock};

pub struct Snapshot {
    pub generation: u64,
    pub rows: ConfigRows,
    pub routes: Vec<Arc<RouteDef>>,
    pub upstreams: BTreeMap<String, UpstreamDef>,
    /// Built by other crates (the limiter instances, the compiled policy), stored by name.
    pub parts: BTreeMap<&'static str, Arc<dyn Any + Send + Sync>>,
}

pub enum RouteLookup {
    Found { route: Arc<RouteDef>, resource_tenant: Option<String> },
    MethodNotAllowed,
    NotFound,
}

impl Snapshot {
    pub fn empty() -> Snapshot {
        Snapshot { generation: 0, rows: ConfigRows::default(), routes: Vec::new(), upstreams: BTreeMap::new(), parts: BTreeMap::new() }
    }

    pub fn from_rows(generation: u64, rows: ConfigRows) -> Snapshot {
        let routes = rows.routes.iter().cloned().map(Arc::new).collect();
        let upstreams = rows.upstreams.iter().map(|u| (u.name.clone(), u.clone())).collect();
        Snapshot { generation, rows, routes, upstreams, parts: BTreeMap::new() }
    }

    pub fn part<T: Any + Send + Sync>(&self, name: &str) -> Option<Arc<T>> {
        self.parts.get(name).and_then(|p| p.clone().downcast::<T>().ok())
    }

    /// The route for a path and method: the longest prefix (by segments) among the routes that
    /// match both; a path some route matches with no route for its method is "method not allowed".
    pub fn lookup(&self, path: &str, method: &str) -> RouteLookup {
        let mut best: Option<(usize, &Arc<RouteDef>)> = None;
        let mut path_matched = false;
        for route in &self.routes {
            let Some(len) = prefix_len(&route.prefix, path) else { continue };
            path_matched = true;
            if !route.allows_method(method) {
                continue;
            }
            if best.map(|(l, _)| len > l).unwrap_or(true) {
                best = Some((len, route));
            }
        }
        match best {
            Some((_, route)) => {
                let resource_tenant = capture(&route.prefix, path, "tenant");
                RouteLookup::Found { route: route.clone(), resource_tenant }
            }
            None if path_matched => RouteLookup::MethodNotAllowed,
            None => RouteLookup::NotFound,
        }
    }
}

fn segments(s: &str) -> Vec<&str> {
    s.strip_prefix('/').unwrap_or(s).split('/').collect()
}

/// `/t/{tenant}/orders` matches `/t/t-acme/orders` and everything below it, segment by segment;
/// `{x}` matches one non-empty segment. Returns the number of prefix segments.
pub fn prefix_len(prefix: &str, path: &str) -> Option<usize> {
    let ps = segments(prefix.trim_end_matches('/'));
    let qs = segments(path);
    if qs.len() < ps.len() {
        return None;
    }
    for (p, q) in ps.iter().zip(qs.iter()) {
        if p.starts_with('{') && p.ends_with('}') {
            if q.is_empty() {
                return None;
            }
        } else if p != q {
            return None;
        }
    }
    Some(ps.len())
}

pub fn capture(prefix: &str, path: &str, name: &str) -> Option<String> {
    let want = format!("{{{}}}", name);
    segments(prefix).into_iter().zip(segments(path)).find(|(p, _)| *p == want).map(|(_, q)| q.to_string())
}

static CURRENT: OnceLock<ArcSwap<Snapshot>> = OnceLock::new();

fn cell() -> &'static ArcSwap<Snapshot> {
    CURRENT.get_or_init(|| ArcSwap::from_pointee(Snapshot::empty()))
}

/// The snapshot in force. Read it per request; never keep it beyond the request.
pub fn current() -> Arc<Snapshot> {
    cell().load_full()
}

pub fn install(s: Snapshot) -> u64 {
    let g = s.generation;
    cell().store(Arc::new(s));
    g
}
