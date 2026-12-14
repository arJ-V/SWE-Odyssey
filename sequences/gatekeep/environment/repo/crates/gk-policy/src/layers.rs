//! The policy layers, in evaluation order (ADR 0003).
pub const ORDER: [&str; 3] = ["platform", "tenant", "route"];

pub fn layer_name(layer: &str) -> Option<&'static str> {
    ORDER.iter().copied().find(|l| *l == layer)
}
