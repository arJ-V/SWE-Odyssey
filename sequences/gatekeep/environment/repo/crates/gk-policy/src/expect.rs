//! Policy tests (ADR 0015): what the repository's bundles decide for named requests, checked
//! offline, without a database or a running gateway.
//!
//! A suite is `policies/tests/<name>.toml`, the expectations for the bundle `<layer>/<name>`. It
//! names credentials (root tokens and API keys, with the tenant and scopes they were issued with)
//! and cases: a credential, a method and a canonical path, and what the gateway must answer. A case
//! runs through what the gateway does before an upstream sees the request, in the gateway's order:
//!
//! 1. the route, from `gateway/routes.toml` (the longest prefix that takes the method);
//! 2. whether the route takes the credential's kind (`credential_not_accepted`);
//! 3. a write route's `scope` (`scope_missing`);
//! 4. the layers (engine.rs), over the newest version of every bundle under `policies/`, which is
//!    what `gatectl deploy` activates (ADR 0003, "Versions").
//!
//! What the tests do not do is compile the bundles against the running system: principal kinds,
//! the scope catalog and supersession against the deployed version are the gateway's check
//! (ADR 0003, "The two checks"), seen at a rehearsal (ADR 0011). A suite passes on what the files
//! say. Bundles that exist only in the database (pushed from the console) are not in the
//! repository, and no suite sees them.
//!
//! The runner is a library so that the test harness (`tests/policies.rs`, `cargo test -p
//! gk-policy --test policies`) and anything else that wants a report (a grader, a pre-push hook) run
//! the same code; it reads files and evaluates, and has no side effects.
pub mod case;
pub mod report;
pub mod suite;
pub mod tree;

pub use case::{run_case, CaseResult, Outcome};
pub use report::Report;
pub use suite::{load_suites, Suite};
pub use tree::Tree;

use std::path::{Path, PathBuf};

/// Where a run reads from. `repo` is a checkout (it holds `gateway/routes.toml` and `policies/`);
/// `tests` is the directory of suites, `policies/tests` unless a caller points elsewhere (a grader
/// runs the start tree's suites against another tree's bundles).
#[derive(Debug, Clone)]
pub struct Inputs {
    pub repo: PathBuf,
    pub tests: PathBuf,
    /// Only the suites for these bundles (`route/bulk`, or a bare name `bulk`); all when empty.
    pub only: Vec<String>,
}

impl Inputs {
    pub fn for_repo(repo: &Path) -> Inputs {
        Inputs { repo: repo.to_path_buf(), tests: repo.join("policies").join("tests"), only: Vec::new() }
    }

    fn wants(&self, suite: &Suite) -> bool {
        self.only.is_empty() || self.only.iter().any(|o| o == &suite.bundle || Some(o.as_str()) == suite.bundle.split_once('/').map(|(_, n)| n))
    }
}

/// Everything wrong with the inputs themselves, as opposed to a case whose answer differs: a suite
/// that does not parse, names a credential it does not define, or a path no route takes. A run
/// with problems has not tested anything it could not read, so it fails.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Problem {
    pub place: String,
    pub what: String,
}

impl Problem {
    pub fn new(place: impl Into<String>, what: impl Into<String>) -> Problem {
        Problem { place: place.into(), what: what.into() }
    }
}

impl std::fmt::Display for Problem {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.place, self.what)
    }
}

/// Load the tree and the suites, run every case, and collect the report. Problems in the tree (a
/// bundle file that does not parse) or in a suite are in the report; they never stop the other
/// suites from running.
pub fn run(inputs: &Inputs) -> Report {
    let mut report = Report::default();
    let tree = match Tree::load(&inputs.repo) {
        Ok(t) => t,
        Err(problems) => {
            report.problems.extend(problems);
            return report;
        }
    };
    report.problems.extend(tree.problems.iter().cloned());
    report.bundles = tree.bundles().map(|b| (format!("{}/{}", b.layer, b.name), b.version)).collect();
    let (suites, problems) = load_suites(&inputs.tests);
    report.problems.extend(problems);
    for suite in suites.iter().filter(|s| inputs.wants(s)) {
        report.add_suite(&tree, suite);
    }
    if inputs.only.is_empty() {
        report.note_coverage(&tree, &suites);
    }
    report
}
