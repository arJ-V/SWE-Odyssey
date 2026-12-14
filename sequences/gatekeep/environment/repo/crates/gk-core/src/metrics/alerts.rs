//! Alert rules (deploy/alerts.toml): what pages or opens a ticket, written against the metrics
//! registry (gateway/metrics.toml) and rendered as PromQL for the monitoring stack (`expr`). The
//! file is data the gateway never reads; `check` holds it to the registry and the runbook before a
//! deploy (`cargo test -p gk-core --test alerts`), and `evaluate` is the reference meaning of a
//! rule over two scrapes `window` apart, which the PromQL must keep.
//!
//! A rule measures one metric:
//! - `increase`: a counter's rise over `window`, summed `by` some of its labels;
//! - `ratio`: that rise over the rise of the counter in `of` (same `by`), once the denominator rose
//!   by at least `min_count`;
//! - `value`: a gauge's current value, the largest `by` its labels.
//!
//! It fires for each group above `above`. `where` narrows the series by label (`"v"`, `"!v"`,
//! `"v*"`). `pending` marks a rule written before its metric exists: `check` skips it until the
//! metric is declared, then holds it like any other.
use super::catalog::Catalog;
use super::scrape::{increase, Matcher, Scrape};
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AlertsFile {
    #[serde(default)]
    pub alert: Vec<Alert>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Alert {
    pub name: String,
    pub metric: String,
    pub measure: String,
    #[serde(default)]
    pub by: Vec<String>,
    #[serde(default, rename = "where")]
    pub matchers: BTreeMap<String, String>,
    #[serde(default)]
    pub of: Option<Denominator>,
    #[serde(default)]
    pub min_count: Option<f64>,
    #[serde(default)]
    pub window: Option<String>,
    pub above: f64,
    pub severity: String,
    pub runbook: String,
    pub summary: String,
    #[serde(default)]
    pub pending: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Denominator {
    pub metric: String,
    #[serde(default, rename = "where")]
    pub matchers: BTreeMap<String, String>,
}

/// One group of one rule over its threshold.
#[derive(Debug, Clone, PartialEq)]
pub struct Firing {
    pub alert: String,
    pub severity: String,
    /// `label=value` for each `by` label.
    pub group: Vec<(String, String)>,
    pub value: f64,
}

pub const SEVERITIES: &[&str] = &["page", "ticket"];
const MIN_WINDOW_S: u64 = 60;
const MAX_WINDOW_S: u64 = 24 * 3600;

impl AlertsFile {
    pub fn parse(text: &str) -> Result<AlertsFile, String> {
        toml::from_str(text).map_err(|e| format!("deploy/alerts.toml: {}", e))
    }

    /// Every problem, one line each (`<alert>: <what>`). `anchors` are the headings of the runbook
    /// (`alerts.md#<anchor>`); `None` skips that part. Pending rules whose metric is not declared
    /// are returned in the second list, not as problems.
    pub fn check(&self, catalog: &Catalog, anchors: Option<&BTreeSet<String>>) -> (Vec<String>, Vec<String>) {
        let mut problems = Vec::new();
        let mut waiting = Vec::new();
        let mut names = BTreeSet::new();
        for a in &self.alert {
            let at = &a.name;
            if !names.insert(a.name.as_str()) {
                problems.push(format!("{}: named twice", at));
            }
            if a.name.is_empty() || !a.name.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-') {
                problems.push(format!("{}: a name is lower-case words joined by -", at));
            }
            if !SEVERITIES.contains(&a.severity.as_str()) {
                problems.push(format!("{}: severity \"{}\" (page or ticket)", at, a.severity));
            }
            if a.summary.trim().is_empty() {
                problems.push(format!("{}: no summary", at));
            }
            match (a.runbook.strip_prefix("alerts.md#"), anchors) {
                (None, _) => problems.push(format!("{}: runbook is alerts.md#<anchor>", at)),
                (Some(anchor), Some(known)) if !known.contains(anchor) => {
                    problems.push(format!("{}: runbook alerts.md has no section #{}", at, anchor))
                }
                _ => {}
            }
            if a.above < 0.0 || !a.above.is_finite() {
                problems.push(format!("{}: above is a number of at least 0", at));
            }
            let Some(decl) = catalog.get(&a.metric) else {
                if a.pending.is_some() {
                    waiting.push(format!("{}: waits for {}", at, a.metric));
                } else {
                    problems.push(format!("{}: metric {} is not declared in gateway/metrics.toml", at, a.metric));
                }
                continue;
            };
            for l in a.by.iter().chain(a.matchers.keys()) {
                if !decl.labels.contains(l) {
                    problems.push(format!("{}: {} has no label \"{}\" (declared: {:?})", at, a.metric, l, decl.labels));
                }
            }
            let window = a.window.as_deref().map(window_s);
            match (a.measure.as_str(), decl.kind.as_str()) {
                ("increase", "counter") | ("ratio", "counter") => match window {
                    None => problems.push(format!("{}: {} needs a window", at, a.measure)),
                    Some(None) => problems.push(format!("{}: window is a duration from 1m to 24h", at)),
                    Some(Some(_)) => {}
                },
                ("value", "gauge") => {
                    if window.is_some() {
                        problems.push(format!("{}: a value rule has no window", at));
                    }
                }
                ("increase", k) | ("ratio", k) => problems.push(format!("{}: {} needs a counter; {} is a {}", at, a.measure, a.metric, k)),
                ("value", k) => problems.push(format!("{}: value needs a gauge; {} is a {}", at, a.metric, k)),
                (m, _) => problems.push(format!("{}: measure \"{}\" (increase, ratio or value)", at, m)),
            }
            match (a.measure.as_str(), &a.of) {
                ("ratio", None) => problems.push(format!("{}: a ratio names its denominator in `of`", at)),
                ("ratio", Some(of)) => {
                    match catalog.get(&of.metric) {
                        None => problems.push(format!("{}: of: metric {} is not declared", at, of.metric)),
                        Some(d) if d.kind != "counter" => problems.push(format!("{}: of: {} is not a counter", at, of.metric)),
                        Some(d) => {
                            for l in a.by.iter().chain(of.matchers.keys()) {
                                if !d.labels.contains(l) {
                                    problems.push(format!("{}: of: {} has no label \"{}\"", at, of.metric, l));
                                }
                            }
                        }
                    }
                    if !(a.above > 0.0 && a.above < 1.0) {
                        problems.push(format!("{}: a ratio's threshold is between 0 and 1", at));
                    }
                }
                (_, Some(_)) => problems.push(format!("{}: only a ratio has `of`", at)),
                _ => {}
            }
            if a.min_count.is_some() && a.measure != "ratio" {
                problems.push(format!("{}: only a ratio has min_count", at));
            }
        }
        (problems, waiting)
    }
}

/// `5m`, `15m`, `1h` in seconds, within the bounds a rule may use.
fn window_s(text: &str) -> Option<u64> {
    crate::clock::parse_duration(text).map(|d| d.as_secs()).filter(|s| (MIN_WINDOW_S..=MAX_WINDOW_S).contains(s))
}

fn matchers(m: &BTreeMap<String, String>) -> Vec<(String, Matcher)> {
    m.iter().map(|(l, v)| (l.clone(), Matcher::parse(v))).collect()
}

fn selector(metric: &str, m: &BTreeMap<String, String>) -> String {
    if m.is_empty() {
        return metric.to_string();
    }
    let parts: Vec<String> = matchers(m).iter().map(|(l, m)| m.promql(l)).collect();
    format!("{}{{{}}}", metric, parts.join(","))
}

impl Alert {
    /// The rule as a PromQL expression (what the monitoring stack evaluates).
    pub fn expr(&self) -> String {
        let by = if self.by.is_empty() { String::new() } else { format!(" by ({})", self.by.join(", ")) };
        let window = self.window.clone().unwrap_or_default();
        let rise = |metric: &str, m: &BTreeMap<String, String>| format!("sum{} (increase({}[{}]))", by, selector(metric, m), window);
        match (self.measure.as_str(), &self.of) {
            ("ratio", Some(of)) => {
                let num = rise(&self.metric, &self.matchers);
                let den = rise(&of.metric, &of.matchers);
                let ratio = format!("{} / {} > {}", num, den, self.above);
                match self.min_count {
                    Some(n) => format!("({}) and {} >= {}", ratio, den, n),
                    None => ratio,
                }
            }
            ("value", _) => format!("max{} ({}) > {}", by, selector(&self.metric, &self.matchers), self.above),
            _ => format!("{} > {}", rise(&self.metric, &self.matchers), self.above),
        }
    }

    /// The groups that fire, given a scrape at the start of the window and one at its end (for a
    /// `value` rule only `after` is read).
    pub fn evaluate(&self, before: &Scrape, after: &Scrape) -> Vec<Firing> {
        let m = matchers(&self.matchers);
        let values: BTreeMap<Vec<String>, f64> = match (self.measure.as_str(), &self.of) {
            ("value", _) => {
                let mut out: BTreeMap<Vec<String>, f64> = BTreeMap::new();
                for s in after.select(&self.metric, &m) {
                    let g: Vec<String> = self.by.iter().map(|l| s.labels.get(l).cloned().unwrap_or_default()).collect();
                    let e = out.entry(g).or_insert(f64::NEG_INFINITY);
                    if s.value > *e {
                        *e = s.value;
                    }
                }
                out
            }
            ("ratio", Some(of)) => {
                let om = matchers(&of.matchers);
                let num = increase(&before.sum_by(&self.metric, &self.by, &m), &after.sum_by(&self.metric, &self.by, &m));
                let den = increase(&before.sum_by(&of.metric, &self.by, &om), &after.sum_by(&of.metric, &self.by, &om));
                den.iter()
                    .filter(|(_, d)| **d > 0.0 && **d >= self.min_count.unwrap_or(0.0))
                    .map(|(g, d)| (g.clone(), num.get(g).copied().unwrap_or(0.0) / d))
                    .collect()
            }
            _ => increase(&before.sum_by(&self.metric, &self.by, &m), &after.sum_by(&self.metric, &self.by, &m)),
        };
        values
            .into_iter()
            .filter(|(_, v)| *v > self.above)
            .map(|(g, value)| Firing {
                alert: self.name.clone(),
                severity: self.severity.clone(),
                group: self.by.iter().cloned().zip(g).collect(),
                value,
            })
            .collect()
    }
}

/// The section anchors of a Markdown runbook: each `## ` or `### ` heading, lower-cased, words
/// joined by `-`, punctuation dropped (what the repository's Markdown renderer links to).
pub fn anchors(markdown: &str) -> BTreeSet<String> {
    markdown
        .lines()
        .filter_map(|l| l.strip_prefix("### ").or_else(|| l.strip_prefix("## ")))
        .map(|h| {
            let kept: String = h.trim().to_lowercase().chars().filter(|c| c.is_ascii_alphanumeric() || *c == ' ' || *c == '-' || *c == '_').collect();
            kept.split_whitespace().collect::<Vec<_>>().join("-")
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const CATALOG: &str = r#"
        [[metric]]
        name = "gk_requests_total"
        kind = "counter"
        labels = ["status"]
        help = "Requests."
        [[metric]]
        name = "gk_upstream_failures_total"
        kind = "counter"
        labels = ["upstream"]
        help = "Failures."
        [[metric]]
        name = "gk_tenant_inflight"
        kind = "gauge"
        labels = ["tenant"]
        help = "In flight."
    "#;

    fn catalog() -> Catalog {
        match Catalog::parse(CATALOG) {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        }
    }

    fn file(text: &str) -> AlertsFile {
        match AlertsFile::parse(text) {
            Ok(f) => f,
            Err(e) => panic!("{}", e),
        }
    }

    fn scrape(text: &str) -> Scrape {
        match Scrape::parse(text) {
            Ok(s) => s,
            Err(e) => panic!("{}", e),
        }
    }

    const RULES: &str = r#"
        [[alert]]
        name = "upstream-failing"
        metric = "gk_upstream_failures_total"
        measure = "increase"
        by = ["upstream"]
        window = "5m"
        above = 10
        severity = "page"
        runbook = "alerts.md#upstream-failing"
        summary = "An upstream fails."

        [[alert]]
        name = "server-errors"
        metric = "gk_requests_total"
        measure = "ratio"
        where = { status = "5*" }
        of = { metric = "gk_requests_total" }
        min_count = 50
        window = "10m"
        above = 0.05
        severity = "page"
        runbook = "alerts.md#server-errors"
        summary = "Many 5xx."

        [[alert]]
        name = "tenant-crowding"
        metric = "gk_tenant_inflight"
        measure = "value"
        by = ["tenant"]
        above = 30
        severity = "ticket"
        runbook = "alerts.md#tenant-crowding"
        summary = "A tenant holds many requests."
    "#;

    #[test]
    fn a_good_file_checks_clean() {
        let anchors: BTreeSet<String> = ["upstream-failing", "server-errors", "tenant-crowding"].iter().map(|s| s.to_string()).collect();
        let (problems, waiting) = file(RULES).check(&catalog(), Some(&anchors));
        assert_eq!(problems, Vec::<String>::new());
        assert!(waiting.is_empty());
    }

    #[test]
    fn rules_are_held_to_the_registry() {
        let bad = file(r#"
            [[alert]]
            name = "Bad_Name"
            metric = "gk_tenant_inflight"
            measure = "increase"
            by = ["route"]
            window = "5m"
            above = 1
            severity = "urgent"
            runbook = "alerts.md#nowhere"
            summary = ""

            [[alert]]
            name = "ratio-without-of"
            metric = "gk_requests_total"
            measure = "ratio"
            window = "2d"
            above = 2
            severity = "page"
            runbook = "ops.md#x"
            summary = "x"

            [[alert]]
            name = "unknown"
            metric = "gk_missing_total"
            measure = "increase"
            window = "5m"
            above = 0
            severity = "ticket"
            runbook = "alerts.md#unknown"
            summary = "x"
        "#);
        let anchors: BTreeSet<String> = ["unknown"].iter().map(|s| s.to_string()).collect();
        let (problems, _) = bad.check(&catalog(), Some(&anchors));
        for want in [
            "Bad_Name: a name is lower-case words joined by -",
            "Bad_Name: severity \"urgent\" (page or ticket)",
            "Bad_Name: no summary",
            "Bad_Name: runbook alerts.md has no section #nowhere",
            "Bad_Name: gk_tenant_inflight has no label \"route\" (declared: [\"tenant\"])",
            "Bad_Name: increase needs a counter; gk_tenant_inflight is a gauge",
            "ratio-without-of: runbook is alerts.md#<anchor>",
            "ratio-without-of: window is a duration from 1m to 24h",
            "ratio-without-of: a ratio names its denominator in `of`",
            "unknown: metric gk_missing_total is not declared in gateway/metrics.toml",
        ] {
            assert!(problems.iter().any(|p| p == want), "missing {:?} in {:#?}", want, problems);
        }
    }

    #[test]
    fn a_pending_rule_waits_then_is_held() {
        let text = r#"
            [[alert]]
            name = "reload-failing"
            metric = "gk_reload_failures_total"
            measure = "increase"
            by = ["bundle"]
            window = "15m"
            above = 0
            severity = "page"
            runbook = "alerts.md#reload-failing"
            summary = "x"
            pending = "not counted yet"
        "#;
        let (problems, waiting) = file(text).check(&catalog(), None);
        assert!(problems.is_empty(), "{:?}", problems);
        assert_eq!(waiting, vec!["reload-failing: waits for gk_reload_failures_total".to_string()]);
        let declared = match Catalog::parse("[[metric]]\nname = \"gk_reload_failures_total\"\nkind = \"counter\"\nlabels = [\"layer\"]\nhelp = \"R.\"\n") {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        };
        let (problems, waiting) = file(text).check(&declared, None);
        assert!(waiting.is_empty());
        assert_eq!(problems, vec!["reload-failing: gk_reload_failures_total has no label \"bundle\" (declared: [\"layer\"])".to_string()]);
    }

    #[test]
    fn promql() {
        let f = file(RULES);
        assert_eq!(f.alert[0].expr(), "sum by (upstream) (increase(gk_upstream_failures_total[5m])) > 10");
        assert_eq!(
            f.alert[1].expr(),
            "(sum (increase(gk_requests_total{status=~\"5.*\"}[10m])) / sum (increase(gk_requests_total[10m])) > 0.05) and sum (increase(gk_requests_total[10m])) >= 50"
        );
        assert_eq!(f.alert[2].expr(), "max by (tenant) (gk_tenant_inflight) > 30");
    }

    #[test]
    fn evaluation_over_two_scrapes() {
        let f = file(RULES);
        let before = scrape("gk_upstream_failures_total{upstream=\"files-svc\"} 4\ngk_upstream_failures_total{upstream=\"orders-svc\"} 1\ngk_requests_total{status=\"200\"} 1000\ngk_requests_total{status=\"502\"} 10\n");
        let after = scrape("gk_upstream_failures_total{upstream=\"files-svc\"} 30\ngk_upstream_failures_total{upstream=\"orders-svc\"} 3\ngk_requests_total{status=\"200\"} 1180\ngk_requests_total{status=\"502\"} 30\ngk_tenant_inflight{tenant=\"t-devco\"} 31\ngk_tenant_inflight{tenant=\"t-devlab\"} 2\n");
        let up = f.alert[0].evaluate(&before, &after);
        assert_eq!(up, vec![Firing { alert: "upstream-failing".into(), severity: "page".into(), group: vec![("upstream".into(), "files-svc".into())], value: 26.0 }]);
        let errors = f.alert[1].evaluate(&before, &after);
        assert_eq!(errors.len(), 1);
        assert!((errors[0].value - 0.1).abs() < 1e-9, "{:?}", errors);
        let crowd = f.alert[2].evaluate(&Scrape::default(), &after);
        assert_eq!(crowd.len(), 1);
        assert_eq!(crowd[0].group, vec![("tenant".to_string(), "t-devco".to_string())]);
    }

    #[test]
    fn a_ratio_waits_for_enough_requests() {
        let f = file(RULES);
        let before = scrape("gk_requests_total{status=\"200\"} 0\n");
        let after = scrape("gk_requests_total{status=\"200\"} 10\ngk_requests_total{status=\"503\"} 10\n");
        assert!(f.alert[1].evaluate(&before, &after).is_empty());
    }

    #[test]
    fn runbook_anchors() {
        let a = anchors("# Alerts\n\n## upstream-failing\ntext\n### Server errors (5xx)\n## not a heading in code\n");
        assert!(a.contains("upstream-failing"));
        assert!(a.contains("server-errors-5xx"));
        assert!(!a.contains("alerts"));
    }
}
