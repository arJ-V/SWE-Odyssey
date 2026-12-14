//! State shared between a limiter instance and the instances that take it over.
use dashmap::DashMap;
use std::sync::Arc;

pub type Shared<V> = Arc<DashMap<String, V>>;

pub fn shared<V>() -> Shared<V> {
    Arc::new(DashMap::new())
}
