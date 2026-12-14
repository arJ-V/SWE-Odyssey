use dashmap::DashMap;
use std::sync::Arc;

pub type Shared<V> = Arc<DashMap<String, V>>;

pub fn shared<V>() -> Shared<V> {
    Arc::new(DashMap::new())
}
