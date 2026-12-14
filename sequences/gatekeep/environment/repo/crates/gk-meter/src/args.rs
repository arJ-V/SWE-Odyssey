//! Command-line arguments: a command, positional words and `--name value` (or `--name=value`)
//! options. Each command says which options it takes and which of them are switches; anything else
//! is refused, so a misspelt option never runs a different export than the one asked for.
use std::collections::BTreeMap;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Args {
    pub positional: Vec<String>,
    options: BTreeMap<String, String>,
}

impl Args {
    /// `values`: options that take a value; `switches`: options that do not.
    pub fn parse(words: &[String], values: &[&str], switches: &[&str]) -> Result<Args, String> {
        let mut a = Args::default();
        let mut it = words.iter();
        while let Some(w) = it.next() {
            if w == "--" {
                a.positional.extend(it.by_ref().cloned());
                break;
            }
            let Some(opt) = w.strip_prefix("--") else {
                a.positional.push(w.clone());
                continue;
            };
            let (name, inline) = match opt.split_once('=') {
                Some((n, v)) => (n, Some(v.to_string())),
                None => (opt, None),
            };
            if switches.contains(&name) {
                if inline.is_some() {
                    return Err(format!("--{} takes no value", name));
                }
                a.options.insert(name.to_string(), String::new());
            } else if values.contains(&name) {
                let v = match inline {
                    Some(v) => v,
                    None => it.next().cloned().ok_or_else(|| format!("--{} needs a value", name))?,
                };
                if a.options.insert(name.to_string(), v).is_some() {
                    return Err(format!("--{} given twice", name));
                }
            } else {
                return Err(format!("unknown option --{}", name));
            }
        }
        Ok(a)
    }

    pub fn value(&self, name: &str) -> Option<&str> {
        self.options.get(name).map(String::as_str)
    }

    pub fn switch(&self, name: &str) -> bool {
        self.options.contains_key(name)
    }

    pub fn at_most(&self, n: usize, usage: &str) -> Result<(), String> {
        if self.positional.len() > n {
            return Err(format!("too many arguments; {}", usage));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(s: &str) -> Vec<String> {
        s.split_whitespace().map(str::to_string).collect()
    }

    #[test]
    fn options_and_words() {
        let a = Args::parse(&w("2026-02-24 --tenant t-acme --excluded --out=/x"), &["tenant", "out"], &["excluded"]).unwrap();
        assert_eq!(a.positional, vec!["2026-02-24"]);
        assert_eq!(a.value("tenant"), Some("t-acme"));
        assert_eq!(a.value("out"), Some("/x"));
        assert!(a.switch("excluded"));
        assert!(!a.switch("replace"));
    }

    #[test]
    fn mistakes_are_refused() {
        assert!(Args::parse(&w("--tenat t-acme"), &["tenant"], &[]).unwrap_err().contains("unknown option"));
        assert!(Args::parse(&w("--tenant"), &["tenant"], &[]).unwrap_err().contains("needs a value"));
        assert!(Args::parse(&w("--excluded=yes"), &[], &["excluded"]).unwrap_err().contains("no value"));
        assert!(Args::parse(&w("--tenant a --tenant b"), &["tenant"], &[]).unwrap_err().contains("twice"));
        let a = Args::parse(&w("a b"), &[], &[]).unwrap();
        assert!(a.at_most(1, "x").is_err());
        assert_eq!(Args::parse(&w("-- --tenant"), &["tenant"], &[]).unwrap().positional, vec!["--tenant"]);
    }
}
