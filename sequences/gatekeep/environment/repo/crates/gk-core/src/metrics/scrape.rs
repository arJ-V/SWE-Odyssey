//! A scrape of `GET /admin/metrics` read back: the Prometheus text format as `exposition()` writes
//! it (and as any Prometheus client would), into samples that alerts evaluate (alerts.rs) and that
//! checks compare against the registry (`undeclared`).
use super::catalog::Catalog;
use std::collections::BTreeMap;

pub type Labels = BTreeMap<String, String>;

#[derive(Debug, Clone, PartialEq)]
pub struct Sample {
    pub name: String,
    pub labels: Labels,
    pub value: f64,
}

/// One label condition of an alert or a query: `l="v"`, `l!="v"`, or a prefix `l=~"v.*"`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Matcher {
    Is(String),
    IsNot(String),
    Prefix(String),
}

impl Matcher {
    /// The alerts file's spelling: `"v"`, `"!v"`, `"v*"`.
    pub fn parse(text: &str) -> Matcher {
        if let Some(v) = text.strip_prefix('!') {
            Matcher::IsNot(v.to_string())
        } else if let Some(v) = text.strip_suffix('*') {
            Matcher::Prefix(v.to_string())
        } else {
            Matcher::Is(text.to_string())
        }
    }

    pub fn matches(&self, value: Option<&str>) -> bool {
        let v = value.unwrap_or("");
        match self {
            Matcher::Is(want) => v == want,
            Matcher::IsNot(want) => v != want,
            Matcher::Prefix(p) => v.starts_with(p.as_str()),
        }
    }

    /// PromQL: `l="v"`, `l!="v"`, `l=~"v.*"`.
    pub fn promql(&self, label: &str) -> String {
        match self {
            Matcher::Is(v) => format!("{}=\"{}\"", label, v),
            Matcher::IsNot(v) => format!("{}!=\"{}\"", label, v),
            Matcher::Prefix(p) => format!("{}=~\"{}.*\"", label, p),
        }
    }
}

#[derive(Debug, Clone, Default)]
pub struct Scrape {
    pub samples: Vec<Sample>,
    /// `# TYPE` lines: metric name to kind.
    pub types: BTreeMap<String, String>,
}

impl Scrape {
    pub fn parse(text: &str) -> Result<Scrape, String> {
        let mut out = Scrape::default();
        for (n, line) in text.lines().enumerate() {
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            if let Some(rest) = line.strip_prefix("# TYPE ") {
                let mut it = rest.split_whitespace();
                if let (Some(name), Some(kind)) = (it.next(), it.next()) {
                    out.types.insert(name.to_string(), kind.to_string());
                }
                continue;
            }
            if line.starts_with('#') {
                continue;
            }
            let sample = sample(line).map_err(|why| format!("line {}: {}: {}", n + 1, why, line))?;
            out.samples.push(sample);
        }
        Ok(out)
    }

    /// The samples of `name` whose labels satisfy every matcher.
    pub fn select<'a>(&'a self, name: &'a str, matchers: &'a [(String, Matcher)]) -> impl Iterator<Item = &'a Sample> + 'a {
        self.samples.iter().filter(move |s| s.name == name && matchers.iter().all(|(l, m)| m.matches(s.labels.get(l).map(String::as_str))))
    }

    /// Sum of the selected samples, grouped by the values of `by` (`sum by (...)`).
    pub fn sum_by(&self, name: &str, by: &[String], matchers: &[(String, Matcher)]) -> BTreeMap<Vec<String>, f64> {
        let mut out = BTreeMap::new();
        for s in self.select(name, matchers) {
            let group = by.iter().map(|l| s.labels.get(l).cloned().unwrap_or_default()).collect();
            *out.entry(group).or_insert(0.0) += s.value;
        }
        out
    }

    /// Series the registry does not declare as they appear: an unknown name, a kind other than the
    /// declared one, or labels other than the declared ones. The gateway creates none (C5); this is
    /// the check from outside.
    pub fn undeclared(&self, catalog: &Catalog) -> Vec<String> {
        let mut out = Vec::new();
        for (name, kind) in &self.types {
            match catalog.get(name) {
                None => out.push(format!("{}: not declared", name)),
                Some(d) if &d.kind != kind => out.push(format!("{}: exposed as {}, declared {}", name, kind, d.kind)),
                Some(_) => {}
            }
        }
        for s in &self.samples {
            let Some(d) = catalog.get(&s.name) else {
                if !self.types.contains_key(&s.name) {
                    out.push(format!("{}: not declared", s.name));
                }
                continue;
            };
            let got: Vec<&String> = s.labels.keys().collect();
            let mut want: Vec<&String> = d.labels.iter().collect();
            want.sort();
            if got != want {
                out.push(format!("{}: labels {:?}, declared {:?}", s.name, got, want));
            }
        }
        out.dedup();
        out
    }
}

/// Per group, how much a counter rose from `before` to `after`. A group whose value fell restarted
/// (the gateway's counters live in its process): its rise is the value after.
pub fn increase(before: &BTreeMap<Vec<String>, f64>, after: &BTreeMap<Vec<String>, f64>) -> BTreeMap<Vec<String>, f64> {
    after
        .iter()
        .map(|(g, a)| {
            let b = before.get(g).copied().unwrap_or(0.0);
            (g.clone(), if *a < b { *a } else { a - b })
        })
        .collect()
}

fn sample(line: &str) -> Result<Sample, &'static str> {
    let (head, value) = match line.find('{') {
        Some(open) => {
            let close = line.rfind('}').ok_or("unclosed label set")?;
            if close < open {
                return Err("unclosed label set");
            }
            let name = &line[..open];
            let labels = labels(&line[open + 1..close])?;
            ((name.to_string(), labels), line[close + 1..].trim())
        }
        None => {
            let mut it = line.splitn(2, char::is_whitespace);
            let name = it.next().unwrap_or("");
            ((name.to_string(), Labels::new()), it.next().unwrap_or("").trim())
        }
    };
    let (name, labels) = head;
    if name.is_empty() || !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == ':') {
        return Err("bad metric name");
    }
    // A timestamp may follow the value.
    let value = value.split_whitespace().next().ok_or("no value")?;
    let value = match value {
        "+Inf" => f64::INFINITY,
        "-Inf" => f64::NEG_INFINITY,
        v => v.parse::<f64>().map_err(|_| "value is not a number")?,
    };
    Ok(Sample { name, labels, value })
}

fn labels(text: &str) -> Result<Labels, &'static str> {
    let mut out = Labels::new();
    let mut chars = text.chars().peekable();
    loop {
        while matches!(chars.peek(), Some(' ') | Some(',')) {
            chars.next();
        }
        if chars.peek().is_none() {
            return Ok(out);
        }
        let mut key = String::new();
        while let Some(c) = chars.peek().copied() {
            if c == '=' {
                break;
            }
            key.push(c);
            chars.next();
        }
        if chars.next() != Some('=') || chars.next() != Some('"') {
            return Err("label is not key=\"value\"");
        }
        let mut value = String::new();
        loop {
            match chars.next() {
                Some('\\') => match chars.next() {
                    Some('n') => value.push('\n'),
                    Some(c) => value.push(c),
                    None => return Err("unterminated label value"),
                },
                Some('"') => break,
                Some(c) => value.push(c),
                None => return Err("unterminated label value"),
            }
        }
        out.insert(key.trim().to_string(), value);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const TEXT: &str = "# HELP gk_requests_total Requests.\n# TYPE gk_requests_total counter\n\
        gk_requests_total{status=\"200\"} 90\ngk_requests_total{status=\"503\"} 7\ngk_requests_total{status=\"404\"} 3\n\
        # HELP gk_snapshot_generation Generation.\n# TYPE gk_snapshot_generation gauge\ngk_snapshot_generation 4\n";

    fn scrape(text: &str) -> Scrape {
        match Scrape::parse(text) {
            Ok(s) => s,
            Err(e) => panic!("{}", e),
        }
    }

    #[test]
    fn reads_what_exposition_writes() {
        let s = scrape(TEXT);
        assert_eq!(s.samples.len(), 4);
        assert_eq!(s.types.get("gk_snapshot_generation").map(String::as_str), Some("gauge"));
        assert_eq!(s.samples[3], Sample { name: "gk_snapshot_generation".into(), labels: Labels::new(), value: 4.0 });
    }

    #[test]
    fn sums_by_label_with_matchers() {
        let s = scrape(TEXT);
        let all = s.sum_by("gk_requests_total", &[], &[]);
        assert_eq!(all.get(&Vec::new()), Some(&100.0));
        let fives = s.sum_by("gk_requests_total", &[], &[("status".into(), Matcher::parse("5*"))]);
        assert_eq!(fives.get(&Vec::new()), Some(&7.0));
        let not_ok = s.sum_by("gk_requests_total", &["status".to_string()], &[("status".into(), Matcher::parse("!200"))]);
        assert_eq!(not_ok.len(), 2);
        assert_eq!(not_ok.get(&vec!["404".to_string()]), Some(&3.0));
    }

    #[test]
    fn escaped_values_timestamps_and_errors() {
        let s = scrape("gk_x_total{a=\"q\\\"uo,te\",b=\"\"} 1.5 1700000000000\n");
        assert_eq!(s.samples[0].labels.get("a").map(String::as_str), Some("q\"uo,te"));
        assert_eq!(s.samples[0].value, 1.5);
        assert!(Scrape::parse("gk_x_total{a=\"1\" 2").is_err());
        assert!(Scrape::parse("gk_x_total{a=1} 2").is_err());
        assert!(Scrape::parse("gk_x_total many").is_err());
    }

    #[test]
    fn increase_survives_a_restart() {
        let before: BTreeMap<Vec<String>, f64> = [(vec!["a".to_string()], 10.0), (vec!["b".to_string()], 5.0)].into_iter().collect();
        let after: BTreeMap<Vec<String>, f64> = [(vec!["a".to_string()], 14.0), (vec!["b".to_string()], 2.0), (vec!["c".to_string()], 1.0)].into_iter().collect();
        let up = increase(&before, &after);
        assert_eq!(up.get(&vec!["a".to_string()]), Some(&4.0));
        assert_eq!(up.get(&vec!["b".to_string()]), Some(&2.0));
        assert_eq!(up.get(&vec!["c".to_string()]), Some(&1.0));
    }

    #[test]
    fn undeclared_series_are_named() {
        let cat = match Catalog::parse("[[metric]]\nname = \"gk_requests_total\"\nkind = \"counter\"\nlabels = [\"status\"]\nhelp = \"R.\"\n") {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        };
        let got = scrape(TEXT).undeclared(&cat);
        assert_eq!(got, vec!["gk_snapshot_generation: not declared".to_string()]);
        let wrong = scrape("# TYPE gk_requests_total gauge\ngk_requests_total{code=\"x\"} 1\n").undeclared(&cat);
        assert_eq!(wrong.len(), 2, "{:?}", wrong);
    }

    #[test]
    fn matcher_promql() {
        assert_eq!(Matcher::parse("5*").promql("status"), "status=~\"5.*\"");
        assert_eq!(Matcher::parse("!none").promql("layer"), "layer!=\"none\"");
        assert_eq!(Matcher::parse("files-svc").promql("upstream"), "upstream=\"files-svc\"");
    }
}
