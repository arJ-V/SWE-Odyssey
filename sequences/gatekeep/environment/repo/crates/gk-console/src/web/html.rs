//! HTML for the console's pages: escaping, the page frame, tables and forms. Pages are built as
//! strings on the server; there is no script on any page and nothing is fetched from elsewhere,
//! so the pages work on a workstation without a network and need no content-security exceptions.
//!
//! Every value that comes from the database or a request goes through `esc` (text and attribute
//! values alike); the builders here take raw values and escape them, so a page handler never
//! concatenates unescaped data. `Raw` marks markup built by these helpers.

/// Markup that is already safe (built by the helpers here, or a constant).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Raw(pub String);

impl Raw {
    pub fn new() -> Raw {
        Raw(String::new())
    }

    pub fn push(&mut self, more: Raw) {
        self.0.push_str(&more.0);
    }

    pub fn push_str(&mut self, constant: &'static str) {
        self.0.push_str(constant);
    }

    pub fn into_string(self) -> String {
        self.0
    }
}

/// Escape text for an HTML text node or a quoted attribute value.
pub fn esc(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#39;"),
            c => out.push(c),
        }
    }
    out
}

/// Escape one path segment for a link (`/ui/tenants/<id>`): everything but unreserved characters
/// is percent-encoded, then the result is escaped for the attribute.
pub fn seg(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

pub fn text(s: &str) -> Raw {
    Raw(esc(s))
}

pub fn link(href: &str, label: &str) -> Raw {
    Raw(format!("<a href=\"{}\">{}</a>", esc(href), esc(label)))
}

pub fn code(s: &str) -> Raw {
    Raw(format!("<code>{}</code>", esc(s)))
}

/// A small coloured label: `ok`, `warn`, `bad` or `muted`.
pub fn badge(kind: &str, label: &str) -> Raw {
    let class = match kind {
        "ok" | "warn" | "bad" | "muted" => kind,
        _ => "muted",
    };
    Raw(format!("<span class=\"badge {}\">{}</span>", class, esc(label)))
}

pub fn h2(title: &str) -> Raw {
    Raw(format!("<h2>{}</h2>", esc(title)))
}

pub fn p(s: &str) -> Raw {
    Raw(format!("<p>{}</p>", esc(s)))
}

pub fn note(s: &str) -> Raw {
    Raw(format!("<p class=\"note\">{}</p>", esc(s)))
}

/// A table: headings, then rows of cells (each already markup).
pub fn table(headings: &[&str], rows: Vec<Vec<Raw>>) -> Raw {
    let mut s = String::from("<table><thead><tr>");
    for h in headings {
        s.push_str(&format!("<th>{}</th>", esc(h)));
    }
    s.push_str("</tr></thead><tbody>");
    if rows.is_empty() {
        s.push_str(&format!("<tr><td colspan=\"{}\" class=\"empty\">none</td></tr>", headings.len().max(1)));
    }
    for row in rows {
        s.push_str("<tr>");
        for cell in row {
            s.push_str("<td>");
            s.push_str(&cell.0);
            s.push_str("</td>");
        }
        s.push_str("</tr>");
    }
    s.push_str("</tbody></table>");
    Raw(s)
}

/// A definition list of (label, value) pairs.
pub fn facts(pairs: Vec<(&str, Raw)>) -> Raw {
    let mut s = String::from("<dl class=\"facts\">");
    for (k, v) in pairs {
        s.push_str(&format!("<dt>{}</dt><dd>{}</dd>", esc(k), v.0));
    }
    s.push_str("</dl>");
    Raw(s)
}

/// A list of comma-separated values, each as code.
pub fn codes(values: &[String]) -> Raw {
    if values.is_empty() {
        return Raw("<span class=\"muted\">none</span>".to_string());
    }
    Raw(values.iter().map(|v| code(v).0).collect::<Vec<_>>().join(", "))
}

/// One form field.
pub enum Field<'a> {
    Hidden { name: &'a str, value: &'a str },
    Text { name: &'a str, label: &'a str, value: &'a str, placeholder: &'a str },
    Password { name: &'a str, label: &'a str },
    Area { name: &'a str, label: &'a str, value: &'a str, rows: u32 },
    Select { name: &'a str, label: &'a str, options: Vec<(String, String)>, selected: &'a str },
    Check { name: &'a str, label: &'a str, checked: bool },
}

/// A `POST` form with the session's CSRF value. `confirm` adds a confirmation checkbox that the
/// handler requires (`confirm=yes`) for destructive actions.
pub fn form(action: &str, csrf: &str, fields: Vec<Field<'_>>, submit: &str, confirm: Option<&str>) -> Raw {
    let mut s = format!("<form method=\"post\" action=\"{}\"><input type=\"hidden\" name=\"csrf\" value=\"{}\">", esc(action), esc(csrf));
    for f in fields {
        match f {
            Field::Hidden { name, value } => s.push_str(&format!("<input type=\"hidden\" name=\"{}\" value=\"{}\">", esc(name), esc(value))),
            Field::Text { name, label, value, placeholder } => s.push_str(&format!(
                "<label>{}<input type=\"text\" name=\"{}\" value=\"{}\" placeholder=\"{}\"></label>",
                esc(label),
                esc(name),
                esc(value),
                esc(placeholder)
            )),
            Field::Password { name, label } => {
                s.push_str(&format!("<label>{}<input type=\"password\" name=\"{}\" autocomplete=\"off\"></label>", esc(label), esc(name)))
            }
            Field::Area { name, label, value, rows } => s.push_str(&format!(
                "<label>{}<textarea name=\"{}\" rows=\"{}\">{}</textarea></label>",
                esc(label),
                esc(name),
                rows,
                esc(value)
            )),
            Field::Select { name, label, options, selected } => {
                s.push_str(&format!("<label>{}<select name=\"{}\">", esc(label), esc(name)));
                for (value, shown) in options {
                    s.push_str(&format!(
                        "<option value=\"{}\"{}>{}</option>",
                        esc(&value),
                        if value == selected { " selected" } else { "" },
                        esc(&shown)
                    ));
                }
                s.push_str("</select></label>");
            }
            Field::Check { name, label, checked } => s.push_str(&format!(
                "<label class=\"check\"><input type=\"checkbox\" name=\"{}\" value=\"yes\"{}> {}</label>",
                esc(name),
                if checked { " checked" } else { "" },
                esc(label)
            )),
        }
    }
    if let Some(c) = confirm {
        s.push_str(&format!("<label class=\"check confirm\"><input type=\"checkbox\" name=\"confirm\" value=\"yes\"> {}</label>", esc(c)));
    }
    s.push_str(&format!("<button type=\"submit\">{}</button></form>", esc(submit)));
    Raw(s)
}

/// An error box: code, message, detail.
pub fn error_box(e: &crate::error::ConsoleError) -> Raw {
    Raw(format!(
        "<div class=\"error\"><strong>{}</strong> {}{}</div>",
        esc(e.code),
        esc(e.message()),
        if e.detail.is_empty() { String::new() } else { format!("<br><span class=\"detail\">{}</span>", esc(&e.detail)) }
    ))
}

/// A notice after a write: what was done, and its correlation id.
pub fn done_box(what: &str, correlation: Option<&str>) -> Raw {
    Raw(format!(
        "<div class=\"done\">{}{}</div>",
        esc(what),
        correlation.map(|c| format!(" <span class=\"muted\">({})</span>", esc(c))).unwrap_or_default()
    ))
}

const STYLE: &str = "body{font:14px/1.45 system-ui,sans-serif;margin:0;color:#1d2430;background:#f6f7f9}\
header{background:#1d2430;color:#fff;padding:8px 20px;display:flex;gap:18px;align-items:center}\
header a{color:#cfe0ff;text-decoration:none}header .db{margin-left:auto;font-size:12px;color:#9fb0c8}\
main{padding:16px 20px;max-width:1200px}h1{font-size:20px;margin:6px 0 12px}h2{font-size:16px;margin:20px 0 8px}\
table{border-collapse:collapse;width:100%;background:#fff;margin:4px 0 12px}th,td{border:1px solid #dde2ea;padding:4px 8px;text-align:left;vertical-align:top}\
th{background:#eef1f6;font-weight:600}td.empty{color:#8a94a6;font-style:italic}code{font:12px ui-monospace,monospace;background:#eef1f6;padding:0 3px}\
.badge{display:inline-block;padding:0 6px;border-radius:8px;font-size:12px}.badge.ok{background:#dff3e4;color:#1e6b34}\
.badge.warn{background:#fff1cc;color:#7a5600}.badge.bad{background:#fde2e1;color:#9b1c1c}.badge.muted{background:#eceff3;color:#5b6577}\
.muted{color:#8a94a6}.note{color:#5b6577;font-size:13px}dl.facts{display:grid;grid-template-columns:max-content auto;gap:2px 16px}dt{color:#5b6577}dd{margin:0}\
form{background:#fff;border:1px solid #dde2ea;padding:10px;margin:8px 0;display:flex;flex-wrap:wrap;gap:8px;align-items:end}\
label{display:flex;flex-direction:column;font-size:12px;color:#5b6577}label.check{flex-direction:row;gap:4px;align-items:center}\
input,select,textarea{font:13px system-ui,sans-serif;padding:3px 5px}button{padding:4px 12px}\
.error{background:#fde2e1;border:1px solid #f3b7b5;padding:8px;margin:8px 0}.done{background:#dff3e4;border:1px solid #b5dfc0;padding:8px;margin:8px 0}\
.detail{font-size:12px}pre{background:#fff;border:1px solid #dde2ea;padding:10px;overflow:auto;font:12px ui-monospace,monospace}\
.chain{font:12px ui-monospace,monospace;color:#5b6577}";

/// The page frame: header with navigation, the operator and the database, then `body`.
pub fn page(title: &str, operator: Option<&str>, database: &str, body: Raw) -> String {
    let nav = if operator.is_some() {
        "<a href=\"/ui/tenants\">Tenants</a><a href=\"/ui/plans\">Plans</a><a href=\"/ui/settings\">Settings</a>\
         <a href=\"/ui/policies\">Policies</a><a href=\"/ui/changes\">Changes</a>"
    } else {
        ""
    };
    let who = match operator {
        Some(o) => format!(
            "{} &middot; <form class=\"inline\" method=\"post\" action=\"/ui/logout\" style=\"display:inline;border:0;padding:0;margin:0;background:none\">\
             <button type=\"submit\">Sign out</button></form>",
            esc(o)
        ),
        None => String::new(),
    };
    format!(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{} · gatekeep console</title>\
         <meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><style>{}</style></head>\
         <body><header><strong>gatekeep console</strong>{}<span class=\"db\">database {} &middot; {}</span></header>\
         <main><h1>{}</h1>{}</main></body></html>",
        esc(title),
        STYLE,
        nav,
        esc(database),
        who,
        esc(title),
        body.0
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escapes_markup_and_quotes() {
        assert_eq!(esc("<script>alert('x')</script>"), "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;");
        assert_eq!(esc("a \"b\" & c"), "a &quot;b&quot; &amp; c");
        assert_eq!(esc("plain"), "plain");
    }

    #[test]
    fn segments_are_percent_encoded() {
        assert_eq!(seg("t-devco"), "t-devco");
        assert_eq!(seg("key:t-devco/sync"), "key%3At-devco%2Fsync");
        assert_eq!(seg("a b\"<"), "a%20b%22%3C");
    }

    #[test]
    fn tables_escape_headings_and_show_empty() {
        let t = table(&["<id>"], vec![]);
        assert!(t.0.contains("<th>&lt;id&gt;</th>"));
        assert!(t.0.contains("none"));
        let t = table(&["id", "name"], vec![vec![text("t-1"), text("<b>")]]);
        assert!(t.0.contains("<td>&lt;b&gt;</td>"));
    }

    #[test]
    fn forms_carry_csrf_and_escape_values() {
        let f = form(
            "/ui/tenants/t-devco/settings",
            "tok\"en",
            vec![Field::Text { name: "value", label: "Value", value: "\"><script>", placeholder: "" }],
            "Save",
            Some("I mean it"),
        );
        assert!(f.0.contains("name=\"csrf\" value=\"tok&quot;en\""));
        assert!(f.0.contains("value=\"&quot;&gt;&lt;script&gt;\""));
        assert!(f.0.contains("name=\"confirm\""));
        assert!(!f.0.contains("<script>"));
    }

    #[test]
    fn badges_take_known_kinds_only() {
        assert!(badge("ok", "live").0.contains("badge ok"));
        assert!(badge("\" onclick=\"x", "live").0.contains("badge muted"));
    }

    #[test]
    fn the_page_frame_escapes_the_title_and_operator() {
        let html = page("<T>", Some("am:<x>"), "gatekeep", Raw::new());
        assert!(html.contains("<title>&lt;T&gt; · gatekeep console</title>"));
        assert!(html.contains("am:&lt;x&gt;"));
        assert!(html.contains("href=\"/ui/tenants\""));
        let anon = page("Sign in", None, "gatekeep", Raw::new());
        assert!(!anon.contains("/ui/tenants"));
    }
}
