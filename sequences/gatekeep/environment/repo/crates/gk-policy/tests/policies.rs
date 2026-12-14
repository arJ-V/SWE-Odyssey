//! The policy tests (ADR 0015): every suite under `policies/tests/` against the newest version of
//! every bundle under `policies/`. `cargo test -p gk-policy --test policies -- --nocapture` prints
//! the whole report, coverage included.
//!
//! Environment (all optional):
//!   GK_POLICY_REPO    the checkout whose `policies/` and `gateway/routes.toml` are tested
//!                     (default: this workspace)
//!   GK_POLICY_TESTS   the directory of suites (default: `<repo>/policies/tests`)
//!   GK_POLICY_ONLY    comma-separated bundles to run the suites of (`route/bulk,sync`)
use gk_policy::expect::{run, Inputs};
use std::path::PathBuf;

fn inputs() -> Inputs {
    let workspace = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let repo = std::env::var_os("GK_POLICY_REPO").map(PathBuf::from).unwrap_or(workspace);
    let mut inputs = Inputs::for_repo(&repo);
    if let Some(dir) = std::env::var_os("GK_POLICY_TESTS") {
        inputs.tests = PathBuf::from(dir);
    }
    if let Ok(only) = std::env::var("GK_POLICY_ONLY") {
        inputs.only = only.split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect();
    }
    inputs
}

#[test]
fn every_suite_passes() {
    let inputs = inputs();
    let report = run(&inputs);
    println!("{}", report);
    assert!(report.ok(), "policy tests in {}: {}\n{}", inputs.tests.display(), report.summary(), report);
    assert!(report.cases() > 0, "no policy tests ran from {}", inputs.tests.display());
}
