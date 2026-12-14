//! The metrics registry (gateway/metrics.toml) read as a file: what alerts (deploy/alerts.toml) and
//! dashboards may name, and the naming rules every declaration keeps. The gateway itself reads the
//! declarations from the database (the config deploy loads them); this module reads the file, for
//! the checks that run before a deploy (`cargo test`, runbook alerts.md).
//!
//! The rules, beyond C5's `gk_<name>`, counter or gauge:
//! - a counter's name ends in `_total`, a gauge's does not (what Prometheus tooling assumes);
//! - labels are lower-case words; `le` and `quantile` are taken by histograms and summaries;
//! - no label is per credential or per request (`actor`, `principal`, `jti`, `key`, `path`,
//!   `correlation_id`, ...): those series grow without bound. Per tenant is the finest grain;
//!   who did what is in the access records (ADR 0010), not in metrics;
//! - every declaration says what it counts in a sentence (`help`, ending with a full stop).
use super::MetricDecl;
use serde::Deserialize;
use std::collections::BTreeSet;

/// Labels that would make one series per credential or per request.
pub const UNBOUNDED_LABELS: &[&str] = &["actor", "principal", "jti", "key", "credential", "login", "path", "raw_target", "correlation_id", "ip", "client"];

/// Labels Prometheus gives a meaning of its own.
pub const RESERVED_LABELS: &[&str] = &["le", "quantile", "job", "instance"];

#[derive(Debug, Clone, Default, Deserialize)]
pub struct Catalog {
    #[serde(default)]
    pub metric: Vec<MetricDecl>,
}

impl Catalog {
    pub fn parse(text: &str) -> Result<Catalog, String> {
        toml::from_str(text).map_err(|e| format!("gateway/metrics.toml: {}", e))
    }

    /// The declarations the snapshot holds (they came from the same file through the config deploy).
    pub fn of(decls: &[MetricDecl]) -> Catalog {
        Catalog { metric: decls.to_vec() }
    }

    pub fn get(&self, name: &str) -> Option<&MetricDecl> {
        self.metric.iter().find(|d| d.name == name)
    }

    pub fn names(&self) -> BTreeSet<&str> {
        self.metric.iter().map(|d| d.name.as_str()).collect()
    }

    /// Whether `name` is declared with every one of `labels`.
    pub fn has_labels(&self, name: &str, labels: &[String]) -> bool {
        self.get(name).map(|d| labels.iter().all(|l| d.labels.contains(l))).unwrap_or(false)
    }

    /// Every rule a declaration breaks, one line each (`<name>: <what>`); empty when the file is
    /// clean.
    pub fn lint(&self) -> Vec<String> {
        let mut out = Vec::new();
        let mut seen = BTreeSet::new();
        for d in &self.metric {
            let at = if d.name.is_empty() { "(unnamed)".to_string() } else { d.name.clone() };
            if !seen.insert(d.name.as_str()) {
                out.push(format!("{}: declared twice", at));
            }
            if !valid_name(&d.name) {
                out.push(format!("{}: a metric is gk_ followed by lower-case words joined by _", at));
            }
            match d.kind.as_str() {
                "counter" if !d.name.ends_with("_total") => out.push(format!("{}: a counter's name ends in _total", at)),
                "gauge" if d.name.ends_with("_total") => out.push(format!("{}: a gauge's name does not end in _total", at)),
                "counter" | "gauge" => {}
                other => out.push(format!("{}: kind \"{}\" (counter or gauge)", at, other)),
            }
            let mut labels = BTreeSet::new();
            for l in &d.labels {
                if !labels.insert(l.as_str()) {
                    out.push(format!("{}: label \"{}\" listed twice", at, l));
                }
                if !valid_label(l) {
                    out.push(format!("{}: label \"{}\" is not a lower-case word", at, l));
                } else if RESERVED_LABELS.contains(&l.as_str()) {
                    out.push(format!("{}: label \"{}\" is reserved by Prometheus", at, l));
                } else if UNBOUNDED_LABELS.contains(&l.as_str()) {
                    out.push(format!("{}: label \"{}\" makes a series per credential or request; per tenant is the finest grain", at, l));
                }
            }
            let help = d.help.trim();
            if help.is_empty() {
                out.push(format!("{}: help is empty", at));
            } else if !help.ends_with('.') {
                out.push(format!("{}: help is a sentence ending with a full stop", at));
            }
        }
        out
    }
}

fn valid_name(name: &str) -> bool {
    match name.strip_prefix("gk_") {
        Some(rest) => !rest.is_empty() && rest.split('_').all(|w| !w.is_empty() && w.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())),
        None => false,
    }
}

fn valid_label(label: &str) -> bool {
    !label.is_empty() && !label.starts_with('_') && label.chars().all(|c| c.is_ascii_lowercase() || c == '_')
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cat(text: &str) -> Catalog {
        match Catalog::parse(text) {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        }
    }

    #[test]
    fn a_clean_file_has_no_findings() {
        let c = cat(r#"
            [[metric]]
            name = "gk_requests_total"
            kind = "counter"
            labels = ["status"]
            help = "Requests answered."

            [[metric]]
            name = "gk_snapshot_generation"
            kind = "gauge"
            help = "Generation in force."
        "#);
        assert_eq!(c.lint(), Vec::<String>::new());
        assert!(c.has_labels("gk_requests_total", &["status".to_string()]));
        assert!(!c.has_labels("gk_requests_total", &["tenant".to_string()]));
        assert!(!c.has_labels("gk_nothing_total", &[]));
    }

    #[test]
    fn counters_end_in_total_and_gauges_do_not() {
        let c = cat(r#"
            [[metric]]
            name = "gk_requests"
            kind = "counter"
            help = "Requests."
            [[metric]]
            name = "gk_inflight_total"
            kind = "gauge"
            help = "In flight."
        "#);
        let lint = c.lint();
        assert!(lint.iter().any(|l| l == "gk_requests: a counter's name ends in _total"), "{:?}", lint);
        assert!(lint.iter().any(|l| l == "gk_inflight_total: a gauge's name does not end in _total"), "{:?}", lint);
    }

    #[test]
    fn per_credential_labels_are_refused() {
        let c = cat(r#"
            [[metric]]
            name = "gk_calls_total"
            kind = "counter"
            labels = ["tenant", "actor", "le"]
            help = "Calls."
        "#);
        let lint = c.lint();
        assert_eq!(lint.len(), 2, "{:?}", lint);
        assert!(lint[0].contains("\"actor\" makes a series per credential"));
        assert!(lint[1].contains("\"le\" is reserved"));
    }

    #[test]
    fn names_help_and_duplicates() {
        let c = cat(r#"
            [[metric]]
            name = "requests_total"
            kind = "counter"
            help = "no full stop"
            [[metric]]
            name = "requests_total"
            kind = "histogram"
            labels = ["Status", "status", "status"]
            help = ""
        "#);
        let lint = c.lint();
        for want in [
            "requests_total: a metric is gk_ followed by lower-case words joined by _",
            "requests_total: help is a sentence ending with a full stop",
            "requests_total: declared twice",
            "requests_total: kind \"histogram\" (counter or gauge)",
            "requests_total: label \"Status\" is not a lower-case word",
            "requests_total: label \"status\" listed twice",
            "requests_total: help is empty",
        ] {
            assert!(lint.iter().any(|l| l == want), "missing {:?} in {:?}", want, lint);
        }
    }

    #[test]
    fn of_snapshot_declarations() {
        let d = MetricDecl { name: "gk_a_total".into(), kind: "counter".into(), labels: vec![], help: "A.".into() };
        let c = Catalog::of(&[d]);
        assert_eq!(c.names().into_iter().collect::<Vec<_>>(), vec!["gk_a_total"]);
    }
}
