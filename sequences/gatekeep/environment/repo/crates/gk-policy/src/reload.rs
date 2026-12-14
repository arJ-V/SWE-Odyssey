//! Compiled policy for a new snapshot: every active bundle version, compiled against the running
//! system (compile.rs), grouped by layer in evaluation order.
use crate::compile::{compile, CompiledBundle};
use crate::dsl;
use crate::layers::{layer_name, ORDER};
use gk_core::snapshot::Snapshot;

#[derive(Debug, Clone, Default)]
pub struct CompiledPolicy {
    pub layers: Vec<(&'static str, Vec<CompiledBundle>)>,
}

impl CompiledPolicy {
    pub fn bundles(&self) -> impl Iterator<Item = &CompiledBundle> {
        self.layers.iter().flat_map(|(_, b)| b.iter())
    }
}

pub fn rebuild(snap: &Snapshot) -> CompiledPolicy {
    let mut out = CompiledPolicy::default();
    for layer in ORDER {
        let mut bundles = Vec::new();
        for row in snap.rows.bundles.iter().filter(|b| b.active && b.layer == layer) {
            match dsl::parse(&row.source).and_then(|b| compile(&b, snap)) {
                Ok(c) => bundles.push(c),
                Err(e) => {
                    eprintln!("policy: {}", e);
                    bundles.push(CompiledBundle::empty(&row.layer, &row.name, row.version));
                }
            }
        }
        if let Some(name) = layer_name(layer) {
            out.layers.push((name, bundles));
        }
    }
    out
}
