//! A run's report: per suite, its cases' results; problems with the inputs; and what no case
//! exercises (the rules of the newest versions no case is decided by, the bundles with no suite).
//! Only failures and problems fail a run; coverage is information for the author of a new version.
use super::case::{run_case, CaseResult};
use super::suite::Suite;
use super::tree::Tree;
use super::Problem;
use std::collections::BTreeSet;
use std::fmt;

#[derive(Debug, Clone, Default)]
pub struct SuiteResult {
    pub file: String,
    pub bundle: String,
    /// The version the suite's bundle was evaluated at; None when the tree has none.
    pub version: Option<i32>,
    pub results: Vec<CaseResult>,
}

impl SuiteResult {
    pub fn failures(&self) -> impl Iterator<Item = &CaseResult> {
        self.results.iter().filter(|r| !r.passed())
    }
}

#[derive(Debug, Clone, Default)]
pub struct Report {
    /// The bundles evaluated, `<layer>/<name>` with the version.
    pub bundles: Vec<(String, i32)>,
    pub suites: Vec<SuiteResult>,
    pub problems: Vec<Problem>,
    /// `<layer>/<name>:<id>` of the newest versions' rules that decide no case.
    pub unexercised: Vec<String>,
    /// Bundles in the tree with no suite.
    pub untested: Vec<String>,
}

impl Report {
    pub fn add_suite(&mut self, tree: &Tree, suite: &Suite) {
        let version = tree.newest(&suite.bundle).map(|f| f.version);
        if version.is_none() {
            self.problems.push(Problem::new(&suite.file, format!("tests {}, which has no version under policies/", suite.bundle)));
        }
        let mut out = SuiteResult { file: suite.file.clone(), bundle: suite.bundle.clone(), version, results: Vec::new() };
        for case in &suite.cases {
            match run_case(tree, suite, case) {
                Ok(r) => out.results.push(r),
                Err(p) => self.problems.push(p),
            }
        }
        self.suites.push(out);
    }

    /// Fill `unexercised` and `untested` from every suite's results (all suites, so a rule decided
    /// by another bundle's suite counts).
    pub fn note_coverage(&mut self, tree: &Tree, suites: &[Suite]) {
        let decided: BTreeSet<&str> = self.suites.iter().flat_map(|s| s.results.iter()).filter_map(|r| r.outcome.rule()).collect();
        let mut unexercised = Vec::new();
        for b in tree.bundles() {
            for r in &b.rules {
                let id = format!("{}/{}:{}", b.layer, b.name, r.id);
                if !decided.contains(id.as_str()) {
                    unexercised.push(id);
                }
            }
        }
        let tested: BTreeSet<&str> = suites.iter().map(|s| s.bundle.as_str()).collect();
        self.untested = tree.bundles().map(|b| format!("{}/{}", b.layer, b.name)).filter(|b| !tested.contains(b.as_str())).collect();
        self.unexercised = unexercised;
    }

    pub fn cases(&self) -> usize {
        self.suites.iter().map(|s| s.results.len()).sum()
    }

    pub fn failures(&self) -> impl Iterator<Item = &CaseResult> {
        self.suites.iter().flat_map(|s| s.failures())
    }

    /// No case failed and every input could be used.
    pub fn ok(&self) -> bool {
        self.problems.is_empty() && self.failures().next().is_none()
    }

    /// One line, for a test's assertion message or a log.
    pub fn summary(&self) -> String {
        let failed = self.failures().count();
        format!(
            "{} suites, {} cases, {} failed, {} problems ({} bundles evaluated)",
            self.suites.len(),
            self.cases(),
            failed,
            self.problems.len(),
            self.bundles.len()
        )
    }
}

impl fmt::Display for Report {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "policy tests: {}", self.summary())?;
        for s in &self.suites {
            let failed = s.failures().count();
            let at = s.version.map(|v| format!("v{}", v)).unwrap_or_else(|| "no version".to_string());
            let verdict = if failed == 0 { "ok".to_string() } else { format!("{} FAILED", failed) };
            writeln!(f, "  {:<34} {:<10} {:>3} cases  {}", s.bundle, at, s.results.len(), verdict)?;
        }
        for r in self.failures() {
            writeln!(f)?;
            writeln!(f, "FAILED {}: \"{}\"", r.suite, r.case)?;
            writeln!(f, "  as {}: {} {}", r.credential, r.method, r.path)?;
            for m in &r.mismatches {
                writeln!(f, "  {}", m)?;
            }
        }
        if !self.problems.is_empty() {
            writeln!(f)?;
            for p in &self.problems {
                writeln!(f, "PROBLEM {}", p)?;
            }
        }
        if !self.untested.is_empty() {
            writeln!(f)?;
            writeln!(f, "no suite: {}", self.untested.join(", "))?;
        }
        if !self.unexercised.is_empty() {
            writeln!(f, "no case is decided by: {}", self.unexercised.join(", "))?;
        }
        Ok(())
    }
}
