//! Rebuilding compiled policy for a new snapshot.
use crate::compile::{compile, CompiledBundle};
use crate::dsl;
use gk_core::snapshot::Snapshot;
use std::collections::BTreeMap;

#[derive(Debug, Clone, Default)]
pub struct CompiledPolicy {
    pub layers: Vec<(&'static str, Vec<CompiledBundle>)>,
    pub errors: Vec<String>,
    pub versions: BTreeMap<String, i32>,
}

pub fn rebuild(snap: &Snapshot, previous: Option<&CompiledPolicy>) -> CompiledPolicy {
    let mut out = CompiledPolicy::default();
    for layer in crate::layers::ORDER {
        let mut bundles = Vec::new();
        for row in snap.rows.bundles.iter().filter(|b| b.layer == layer) {
            let key = format!("{}/{}", row.layer, row.name);
            out.versions.insert(key.clone(), row.version);
            let prev = previous.and_then(|p| {
                p.layers.iter().flat_map(|(_, bs)| bs.iter()).find(|b| b.layer == row.layer && b.name == row.name)
            });
            match dsl::parse(&row.source).and_then(|b| compile(&b, snap, prev)) {
                Ok(c) => bundles.push(c),
                Err(e) => {
                    out.errors.push(e.clone());
                    eprintln!("policy: {}", e);
                    bundles.push(CompiledBundle { layer: row.layer.clone(), name: row.name.clone(), version: row.version, rules: vec![] });
                }
            }
        }
        let name: &'static str = match layer {
            "platform" => "platform",
            "tenant" => "tenant",
            _ => "route",
        };
        out.layers.push((name, bundles));
    }
    out
}
