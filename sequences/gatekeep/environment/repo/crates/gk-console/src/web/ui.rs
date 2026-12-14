//! The HTML pages, `/ui/` (docs/console/pages.md). Each page is the JSON API's data rendered for a
//! person: the handlers call the same modules (tenants, credentials, settings, plans, policies) with
//! the signed-in operator, so a page can do nothing the API would refuse.
//!
//! A `POST` checks the session's CSRF field, then the operator's capability, then does the write
//! and renders the page it came from with a notice of what was done (or the error). Destructive
//! writes (revocation, removing a setting, withdrawing a scope) also need the form's confirmation
//! box.
//!
//! What a page lists follows what the database holds: the credential kinds come from
//! `credentials::kinds`, so a kind whose table a release drops disappears from the pages with it.
use super::html::{self, badge, code, codes, esc, facts, form, link, note, seg, table, text, Field, Raw};
use super::UiOperator;
use crate::chains::ChildEntry;
use crate::credentials::{self, InventoryFilter, Kind, RevokeRequest};
use crate::error::ConsoleError;
use crate::operators::Can;
use crate::{changes, clock, plans, policies, settings, tenants, App};
use axum::extract::rejection::{FormRejection, QueryRejection};
use axum::extract::{Form, Path, Query, State};
use axum::response::{Html, IntoResponse, Redirect, Response};
use http::{HeaderValue, StatusCode};
use std::collections::HashMap;
use std::sync::Arc;

type Fields = HashMap<String, String>;
type FormResult = Result<Form<Fields>, FormRejection>;

/// What a page shows above its content after a write.
enum Notice {
    None,
    Done(String, Option<String>),
    Failed(ConsoleError),
}

impl Notice {
    fn render(&self) -> Raw {
        match self {
            Notice::None => Raw::new(),
            Notice::Done(what, corr) => html::done_box(what, corr.as_deref()),
            Notice::Failed(e) => html::error_box(e),
        }
    }

    fn status(&self) -> StatusCode {
        match self {
            Notice::Failed(e) => e.status(),
            _ => StatusCode::OK,
        }
    }
}

fn respond(app: &App, ui: Option<&UiOperator>, title: &str, notice: &Notice, body: Raw) -> Response {
    let mut all = notice.render();
    all.push(body);
    let page = html::page(title, ui.map(|u| u.op.name.as_str()), &app.config.database, all);
    let mut resp = Html(page).into_response();
    *resp.status_mut() = notice.status();
    resp
}

/// A page whose content could not be read: the error alone.
fn failed(app: &App, ui: &UiOperator, title: &str, e: ConsoleError) -> Response {
    respond(app, Some(ui), title, &Notice::Failed(e), Raw::new())
}

fn field<'a>(f: &'a Fields, name: &str) -> &'a str {
    f.get(name).map(|s| s.as_str()).unwrap_or("")
}

fn checked(f: &Fields, name: &str) -> bool {
    field(f, name) == "yes"
}

/// The form's fields, after its CSRF check. A form that fails it is answered with the error alone,
/// before anything reads the database.
fn posted(ui: &UiOperator, form: FormResult) -> Result<Fields, ConsoleError> {
    let Form(f) = form.map_err(|e| ConsoleError::bad_request(format!("form: {}", e.body_text())))?;
    ui.check_csrf(field(&f, "csrf"))?;
    Ok(f)
}

fn require_confirm(f: &Fields) -> Result<(), ConsoleError> {
    if checked(f, "confirm") {
        Ok(())
    } else {
        Err(ConsoleError::bad_request("tick the confirmation box to do this"))
    }
}

fn state_badge(revoked: bool, expired: bool) -> Raw {
    match (revoked, expired) {
        (true, _) => badge("bad", "revoked"),
        (false, true) => badge("muted", "expired"),
        (false, false) => badge("ok", "live"),
    }
}

// --- sign in --------------------------------------------------------------------------------------

pub async fn home() -> Redirect {
    Redirect::to("/ui/tenants")
}

fn login_body(app: &App) -> Raw {
    let mut b = Raw::new();
    if app.operators.development {
        b.push(note("Development console: the token is in .gatekeep/console-token in the repository (operator dev:<you>)."));
    }
    b.push(Raw(
        "<form method=\"post\" action=\"/ui/login\"><label>Console token<input type=\"password\" name=\"token\" autocomplete=\"off\" autofocus></label>\
         <button type=\"submit\">Sign in</button></form>"
            .to_string(),
    ));
    b
}

pub async fn login_page(State(app): State<Arc<App>>) -> Response {
    respond(&app, None, "Sign in", &Notice::None, login_body(&app))
}

pub async fn login(State(app): State<Arc<App>>, form: FormResult) -> Response {
    let f = match form {
        Ok(Form(f)) => f,
        Err(e) => return respond(&app, None, "Sign in", &Notice::Failed(ConsoleError::bad_request(e.body_text())), login_body(&app)),
    };
    let Some(op) = app.operators.authenticate(field(&f, "token")) else {
        let e = ConsoleError::new("unauthorized").detail("that token is not a console operator's");
        return respond(&app, None, "Sign in", &Notice::Failed(e), login_body(&app));
    };
    let (id, _) = match app.sessions.start(&op.name) {
        Ok(s) => s,
        Err(e) => return respond(&app, None, "Sign in", &Notice::Failed(e), login_body(&app)),
    };
    let mut resp = Redirect::to("/ui/tenants").into_response();
    if let Ok(v) = HeaderValue::from_str(&super::session::set_cookie(&id, app.config.session_ttl_s, false)) {
        resp.headers_mut().insert(http::header::SET_COOKIE, v);
    }
    eprintln!("gk-console: {} signed in", op.name);
    resp
}

pub async fn logout(State(app): State<Arc<App>>, ui: UiOperator, form: FormResult) -> Response {
    if let Err(e) = posted(&ui, form) {
        return failed(&app, &ui, "Sign out", e);
    }
    app.sessions.end(&ui.session_id);
    let mut resp = Redirect::to("/ui/login").into_response();
    if let Ok(v) = HeaderValue::from_str(&super::session::clear_cookie()) {
        resp.headers_mut().insert(http::header::SET_COOKIE, v);
    }
    resp
}

// --- tenants --------------------------------------------------------------------------------------

async fn tenants_page(app: &App, ui: &UiOperator, filter: &tenants::ListFilter, notice: Notice) -> Response {
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(app, ui, "Tenants", e),
    };
    let (list, plan_names) = match (tenants::list(&c, filter).await, plans::list(&c).await) {
        (Ok(l), Ok(p)) => (l, p.into_iter().map(|p| p.name).collect::<Vec<_>>()),
        (Err(e), _) | (_, Err(e)) => return failed(app, ui, "Tenants", e),
    };
    let mut b = Raw(format!(
        "<form method=\"get\" action=\"/ui/tenants\"><label>Search<input type=\"text\" name=\"q\" value=\"{}\"></label>\
         <label>Plan<input type=\"text\" name=\"plan\" value=\"{}\"></label><button type=\"submit\">Filter</button></form>",
        esc(filter.q.as_deref().unwrap_or("")),
        esc(filter.plan.as_deref().unwrap_or(""))
    ));
    let rows = list
        .iter()
        .map(|t| {
            vec![
                link(&format!("/ui/tenants/{}", seg(&t.tenant.id)), &t.tenant.id),
                text(&t.tenant.name),
                code(&t.tenant.plan),
                text(&t.live_tokens.to_string()),
                text(&t.live_api_keys.to_string()),
                link(&format!("/ui/tenants/{}/settings", seg(&t.tenant.id)), &t.settings.to_string()),
            ]
        })
        .collect();
    b.push(table(&["Tenant", "Name", "Plan", "Live tokens", "Live API keys", "Settings"], rows));
    b.push(note(&format!("{} tenant(s)", list.len())));
    if ui.op.may(Can::Tenants) {
        b.push(html::h2("New tenant"));
        b.push(form(
            "/ui/tenants",
            &ui.session.csrf,
            vec![
                Field::Text { name: "id", label: "Id", value: "", placeholder: "t-example" },
                Field::Text { name: "name", label: "Name", value: "", placeholder: "Example Ltd" },
                Field::Select { name: "plan", label: "Plan", options: plan_names.iter().map(|p| (p.clone(), p.clone())).collect(), selected: "" },
            ],
            "Create",
            None,
        ));
        b.push(note("A new tenant gets an active token key; its credentials are issued separately."));
    }
    respond(app, Some(ui), "Tenants", &notice, b)
}

pub async fn tenants(State(app): State<Arc<App>>, ui: UiOperator, q: Result<Query<tenants::ListFilter>, QueryRejection>) -> Response {
    let filter = q.map(|Query(f)| f).unwrap_or_default();
    tenants_page(&app, &ui, &filter, Notice::None).await
}

pub async fn create_tenant(State(app): State<Arc<App>>, ui: UiOperator, form: FormResult) -> Response {
    let f = match posted(&ui, form) {
        Ok(f) => f,
        Err(e) => return failed(&app, &ui, "Refused", e),
    };
    let result = async {
        ui.op.require(Can::Tenants)?;
        app.writable()?;
        let new = tenants::NewTenant { id: field(&f, "id").trim().to_string(), name: field(&f, "name").trim().to_string(), plan: field(&f, "plan").to_string() };
        let at = app.business_now().await;
        let mut c = app.pool.get().await?;
        tenants::create(&mut c, &ui.op, at, &new).await
    }
    .await;
    match result {
        Ok(created) => {
            let id = created.tenant.id.clone();
            tenant_page(&app, &ui, &id, Notice::Done(format!("Tenant {} created with token key {}", id, created.token_key), Some(created.correlation_id))).await
        }
        Err(e) => tenants_page(&app, &ui, &tenants::ListFilter::default(), Notice::Failed(e)).await,
    }
}

async fn tenant_page(app: &App, ui: &UiOperator, id: &str, notice: Notice) -> Response {
    let title = format!("Tenant {}", id);
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(app, ui, &title, e),
    };
    let d = match tenants::detail(&c, id).await {
        Ok(d) => d,
        Err(e) => return failed(app, ui, &title, e),
    };
    let recent = changes::list(&c, Some(id), 10).await.unwrap_or_default();
    let plan_names: Vec<String> = plans::list(&c).await.map(|p| p.into_iter().map(|p| p.name).collect()).unwrap_or_default();
    let tid = seg(id);
    let mut credential_counts = vec![
        format!("{} live root token(s), {} revoked", d.tokens.live, d.tokens.revoked),
        format!("{} live API key(s), {} revoked", d.api_keys.live, d.api_keys.revoked),
    ];
    if let Some(ch) = d.children {
        credential_counts.push(format!("{} live child(ren) from the child endpoint, {} revoked", ch.live, ch.revoked));
    }
    if let Some(n) = d.basic_logins {
        credential_counts.push(format!("{} legacy Basic login(s)", n));
    }
    let keys: Vec<String> = d.token_keys.iter().map(|k| format!("{} ({})", k.kid, k.state.as_str())).collect();
    let mut b = facts(vec![
        ("Name", text(&d.tenant.name)),
        ("Plan", Raw(format!("{} &middot; {}", code(&d.tenant.plan).0, link("/ui/plans", "plans").0))),
        ("Plan scopes", codes(&d.plan_scopes)),
        ("Token keys", codes(&keys)),
        ("Credentials", Raw(format!("{}<br>{}", esc(&credential_counts.join("; ")), link(&format!("/ui/tenants/{}/credentials", tid), "inventory").0))),
        ("Settings", link(&format!("/ui/tenants/{}/settings", tid), &format!("{} setting(s)", d.settings))),
    ]);
    if ui.op.may(Can::Tenants) {
        b.push(html::h2("Change"));
        b.push(form(
            &format!("/ui/tenants/{}", tid),
            &ui.session.csrf,
            vec![
                Field::Text { name: "name", label: "Name", value: &d.tenant.name, placeholder: "" },
                Field::Select { name: "plan", label: "Plan", options: plan_names.iter().map(|p| (p.clone(), p.clone())).collect(), selected: &d.tenant.plan },
            ],
            "Save",
            None,
        ));
        b.push(note("A plan change reaches credentials issued afterwards; tokens already issued keep their scopes."));
    }
    b.push(html::h2("Recent console changes"));
    b.push(changes_table(&recent));
    respond(app, Some(ui), &title, &notice, b)
}

pub async fn tenant(State(app): State<Arc<App>>, ui: UiOperator, Path(id): Path<String>) -> Response {
    tenant_page(&app, &ui, &id, Notice::None).await
}

pub async fn update_tenant(State(app): State<Arc<App>>, ui: UiOperator, Path(id): Path<String>, form: FormResult) -> Response {
    let f = match posted(&ui, form) {
        Ok(f) => f,
        Err(e) => return failed(&app, &ui, "Refused", e),
    };
    let result = async {
        ui.op.require(Can::Tenants)?;
        app.writable()?;
        let patch = tenants::TenantPatch {
            name: Some(field(&f, "name").to_string()).filter(|n| !n.is_empty()),
            plan: Some(field(&f, "plan").to_string()).filter(|p| !p.is_empty()),
        };
        let at = app.business_now().await;
        let mut c = app.pool.get().await?;
        tenants::update(&mut c, &ui.op, at, &id, &patch).await
    }
    .await;
    let notice = match result {
        Ok(u) if u.correlation_id.is_none() => Notice::Done("Nothing changed".to_string(), None),
        Ok(u) => {
            let mut what = format!("{} saved", u.tenant.id);
            if let Some(n) = u.tokens_keeping_old_scopes {
                what.push_str(&format!("; {} live root token(s) keep the scopes of the {} plan until they expire", n, u.previous.plan));
            }
            Notice::Done(what, u.correlation_id)
        }
        Err(e) => Notice::Failed(e),
    };
    tenant_page(&app, &ui, &id, notice).await
}

// --- credentials ------------------------------------------------------------------------------------

fn chain_text(c: &ChildEntry) -> Raw {
    Raw(format!("<span class=\"chain\">{}</span>", esc(&c.chain.join(" \u{2192} "))))
}

fn revoke_form(ui: &UiOperator, tenant: &str, id: &str, children: bool) -> Raw {
    let mut fields = vec![
        Field::Hidden { name: "tenant", value: tenant },
        Field::Hidden { name: "id", value: id },
        Field::Text { name: "reason", label: "Reason", value: "", placeholder: "ticket, lost laptop, ..." },
    ];
    if children {
        fields.push(Field::Check { name: "with_children", label: "and its children", checked: false });
    }
    form("/ui/credentials/revoke", &ui.session.csrf, fields, "Revoke", Some("revoke"))
}

async fn credentials_page(app: &App, ui: &UiOperator, id: &str, all: bool, notice: Notice) -> Response {
    let title = format!("Credentials of {}", id);
    let now = app.business_now().await;
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(app, ui, &title, e),
    };
    let inv = match credentials::inventory(&c, id, &InventoryFilter { all, ..Default::default() }, now).await {
        Ok(i) => i,
        Err(e) => return failed(app, ui, &title, e),
    };
    let tid = seg(id);
    let may_revoke = ui.op.may(Can::Revoke) && !app.config.read_only;
    let mut b = Raw(format!(
        "<p>{} &middot; business time {} &middot; {}</p>",
        link(&format!("/ui/tenants/{}", tid), &format!("tenant {}", id)).0,
        esc(&clock::fmt(now)),
        if all {
            link(&format!("/ui/tenants/{}/credentials", tid), "live only").0
        } else {
            link(&format!("/ui/tenants/{}/credentials?all=true", tid), "include revoked and expired").0
        }
    ));

    b.push(html::h2("Root tokens"));
    if inv.kinds.contains(&Kind::Child) {
        b.push(note("Children minted by the child endpoint are listed under the root token they descend from, with their chain."));
    }
    let mut rows = Vec::new();
    for r in &inv.tokens.roots {
        let mut actions = Raw::new();
        if may_revoke && !r.token.revoked {
            actions.push(revoke_form(ui, id, &format!("token:{}", r.token.jti), !r.children.is_empty()));
        }
        rows.push(vec![
            code(&r.token.jti),
            text(&r.token.sub),
            codes(&r.token.scopes),
            text(&clock::fmt_day(r.token.issued_at)),
            text(&format!("{} ({})", clock::fmt_day(r.token.exp), clock::relative(r.token.exp, now))),
            state_badge(r.token.revoked, r.expired),
            actions,
        ]);
        for ch in &r.children {
            let mut state = state_badge(ch.child.revoked, ch.expired);
            if ch.ancestor_revoked {
                state.push(badge("warn", "ancestor revoked"));
            }
            let mut actions = Raw::new();
            if may_revoke && !ch.child.revoked {
                actions.push(revoke_form(ui, id, &format!("token:{}", ch.child.jti), false));
            }
            let mut what = chain_text(ch);
            if let Some(l) = &ch.child.label {
                what.push(Raw(format!(" <span class=\"muted\">label {}</span>", esc(l))));
            }
            if let Some(p) = &ch.child.path_prefix {
                what.push(Raw(format!(" <span class=\"muted\">prefix {}</span>", esc(p))));
            }
            rows.push(vec![
                Raw(format!("&nbsp;&nbsp;\u{21b3} {}", code(&ch.child.jti).0)),
                what,
                codes(&ch.child.scopes),
                text(""),
                text(&format!("{} ({})", clock::fmt_day(ch.child.exp), clock::relative(ch.child.exp, now))),
                state,
                actions,
            ]);
        }
    }
    b.push(table(&["Token", "Subject / chain", "Scopes", "Issued", "Expires", "State", ""], rows));
    if !inv.tokens.orphans.is_empty() {
        b.push(html::h2("Children whose chain does not reach a root token"));
        let rows = inv
            .tokens
            .orphans
            .iter()
            .map(|ch| vec![code(&ch.child.jti), chain_text(ch), codes(&ch.child.scopes), state_badge(ch.child.revoked, ch.expired)])
            .collect();
        b.push(table(&["Child", "Chain", "Scopes", "State"], rows));
    }

    b.push(html::h2("API keys"));
    let rows = inv
        .api_keys
        .iter()
        .map(|k| {
            let mut actions = Raw::new();
            if may_revoke && !k.revoked {
                actions.push(revoke_form(ui, id, &k.identity(), false));
            }
            vec![code(&k.identity()), codes(&k.scopes), code(&format!("{}...", k.hash_prefix)), state_badge(k.revoked, false), actions]
        })
        .collect();
    b.push(table(&["Key", "Scopes", "SHA-256", "State", ""], rows));
    if let Some(logins) = &inv.basic_logins {
        b.push(html::h2("Legacy Basic logins"));
        let rows = logins.iter().map(|l| vec![code(&format!("basic:{}", l.login)), codes(&l.scopes), text(&l.contact)]).collect();
        b.push(table(&["Login", "Scopes", "Contact"], rows));
    }

    b.push(html::h2("Token keys"));
    let rows = inv
        .token_keys
        .iter()
        .map(|k| {
            let kind = match k.state {
                crate::model::KeyState::Active => "ok",
                crate::model::KeyState::VerifyOnly => "warn",
                crate::model::KeyState::Retired => "muted",
            };
            vec![code(&k.kid), badge(kind, k.state.as_str())]
        })
        .collect();
    b.push(table(&["Key id", "State"], rows));
    respond(app, Some(ui), &title, &notice, b)
}

#[derive(Debug, Default, serde::Deserialize)]
pub struct AllQuery {
    #[serde(default)]
    pub all: bool,
}

pub async fn credentials(State(app): State<Arc<App>>, ui: UiOperator, Path(id): Path<String>, q: Result<Query<AllQuery>, QueryRejection>) -> Response {
    let all = q.map(|Query(a)| a.all).unwrap_or(false);
    credentials_page(&app, &ui, &id, all, Notice::None).await
}

pub async fn revoke(State(app): State<Arc<App>>, ui: UiOperator, form: FormResult) -> Response {
    let f = match posted(&ui, form) {
        Ok(f) => f,
        Err(e) => return failed(&app, &ui, "Refused", e),
    };
    let tenant = field(&f, "tenant").to_string();
    let result = async {
        ui.op.require(Can::Revoke)?;
        app.writable()?;
        require_confirm(&f)?;
        let req = RevokeRequest { reason: field(&f, "reason").to_string(), with_children: checked(&f, "with_children") };
        let at = app.business_now().await;
        let mut c = app.pool.get().await?;
        credentials::revoke(&mut c, &ui.op, at, field(&f, "id"), &req).await
    }
    .await;
    let notice = match &result {
        Ok(r) => Notice::Done(format!("Revoked {}", r.revoked.join(", ")), Some(r.correlation_id.clone())),
        Err(e) => Notice::Failed(e.clone()),
    };
    let tenant = match &result {
        Ok(r) => r.tenant.clone(),
        Err(_) => tenant,
    };
    if crate::ids::tenant(&tenant).is_err() {
        return respond(&app, Some(&ui), "Revoke", &notice, Raw::new());
    }
    credentials_page(&app, &ui, &tenant, false, notice).await
}

// --- settings -----------------------------------------------------------------------------------------

async fn tenant_settings_page(app: &App, ui: &UiOperator, id: &str, notice: Notice) -> Response {
    let title = format!("Settings of {}", id);
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(app, ui, &title, e),
    };
    if let Err(e) = tenants::get(&c, id).await {
        return failed(app, ui, &title, e);
    }
    let list = match settings::list(&c, Some(id), None).await {
        Ok(l) => l,
        Err(e) => return failed(app, ui, &title, e),
    };
    let tid = seg(id);
    let mut b = Raw(format!("<p>{}</p>", link(&format!("/ui/tenants/{}", tid), &format!("tenant {}", id)).0));
    let rows = list
        .iter()
        .map(|s| {
            let mut actions = Raw::new();
            if ui.op.may_write_setting(&s.key) && !app.config.read_only {
                actions.push(form(
                    &format!("/ui/tenants/{}/settings", tid),
                    &ui.session.csrf,
                    vec![Field::Hidden { name: "key", value: &s.key }, Field::Hidden { name: "remove", value: "yes" }],
                    "Remove",
                    Some("remove"),
                ));
            }
            vec![code(&s.key), text(&s.value), text(&clock::fmt(s.updated_at)), text(&s.updated_by), actions]
        })
        .collect();
    b.push(table(&["Key", "Value", "Updated", "By", ""], rows));
    if ui.op.may(Can::Settings) && !app.config.read_only {
        b.push(html::h2("Record a setting"));
        b.push(form(
            &format!("/ui/tenants/{}/settings", tid),
            &ui.session.csrf,
            vec![
                Field::Text { name: "key", label: "Key", value: "", placeholder: "billing.invoice_day" },
                Field::Text { name: "value", label: "Value", value: "", placeholder: "" },
            ],
            "Save",
            None,
        ));
        b.push(note(&format!(
            "You may write keys in: {}. Every change is recorded with your name and notifies the gateway.",
            ui.op.settings.join(", ")
        )));
    }
    respond(app, Some(ui), &title, &notice, b)
}

pub async fn tenant_settings(State(app): State<Arc<App>>, ui: UiOperator, Path(id): Path<String>) -> Response {
    tenant_settings_page(&app, &ui, &id, Notice::None).await
}

pub async fn write_setting(State(app): State<Arc<App>>, ui: UiOperator, Path(id): Path<String>, form: FormResult) -> Response {
    let f = match posted(&ui, form) {
        Ok(f) => f,
        Err(e) => return failed(&app, &ui, "Refused", e),
    };
    let result = async {
        app.writable()?;
        let key = field(&f, "key").trim().to_string();
        let remove = checked(&f, "remove");
        if remove {
            require_confirm(&f)?;
        }
        let value = field(&f, "value").to_string();
        let at = app.business_now().await;
        let mut c = app.pool.get().await?;
        settings::write(&mut c, &ui.op, at, &id, &key, if remove { None } else { Some(value.as_str()) }).await
    }
    .await;
    let notice = match result {
        Ok(w) if !w.changed => Notice::Done(format!("{} unchanged", w.key), None),
        Ok(w) if w.value.is_none() => Notice::Done(format!("{} removed", w.key), w.correlation_id),
        Ok(w) => Notice::Done(format!("{} saved", w.key), w.correlation_id),
        Err(e) => Notice::Failed(e),
    };
    tenant_settings_page(&app, &ui, &id, notice).await
}

#[derive(Debug, Default, serde::Deserialize)]
pub struct PrefixQuery {
    pub prefix: Option<String>,
}

pub async fn settings_overview(State(app): State<Arc<App>>, ui: UiOperator, q: Result<Query<PrefixQuery>, QueryRejection>) -> Response {
    let prefix = q.ok().and_then(|Query(p)| p.prefix).filter(|p| !p.is_empty());
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(&app, &ui, "Settings", e),
    };
    let keys = match settings::key_use(&c, prefix.as_deref()).await {
        Ok(k) => k,
        Err(e) => return failed(&app, &ui, "Settings", e),
    };
    let mut b = Raw(format!(
        "<form method=\"get\" action=\"/ui/settings\"><label>Key prefix<input type=\"text\" name=\"prefix\" value=\"{}\"></label>\
         <button type=\"submit\">Filter</button></form>",
        esc(prefix.as_deref().unwrap_or(""))
    ));
    let rows = keys.iter().map(|k| vec![code(&k.key), text(&k.tenants.to_string()), text(&clock::fmt(k.last_updated_at))]).collect();
    b.push(table(&["Key", "Tenants", "Last updated"], rows));
    b.push(note("Keys in use across tenants. A tenant's values are on its settings page."));
    respond(&app, Some(&ui), "Settings", &Notice::None, b)
}

// --- plans ----------------------------------------------------------------------------------------------

async fn plans_page(app: &App, ui: &UiOperator, notice: Notice) -> Response {
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(app, ui, "Plans", e),
    };
    let (list, catalog) = match (plans::list(&c).await, plans::catalog(&c).await) {
        (Ok(l), Ok(cat)) => (l, cat),
        (Err(e), _) | (_, Err(e)) => return failed(app, ui, "Plans", e),
    };
    let rows = list
        .iter()
        .map(|p| vec![code(&p.name), codes(&p.scopes), link(&format!("/ui/tenants?plan={}", seg(&p.name)), &p.tenants.to_string())])
        .collect();
    let mut b = table(&["Plan", "Scopes", "Tenants"], rows);
    if ui.op.may(Can::Plans) && !app.config.read_only {
        b.push(html::h2("Change a plan"));
        b.push(form(
            "/ui/plans",
            &ui.session.csrf,
            vec![
                Field::Text { name: "plan", label: "Plan", value: "", placeholder: "growth" },
                Field::Select { name: "scope", label: "Scope", options: catalog.iter().map(|s| (s.scope.clone(), s.scope.clone())).collect(), selected: "" },
                Field::Select {
                    name: "action",
                    label: "Action",
                    options: vec![("grant".to_string(), "grant".to_string()), ("withdraw".to_string(), "withdraw".to_string())],
                    selected: "grant",
                },
            ],
            "Apply",
            Some("apply to every tenant on the plan"),
        ));
        b.push(note("Credentials issued afterwards get the plan's scopes; tokens already issued keep theirs."));
    }
    b.push(html::h2("Scope catalog"));
    let rows = catalog.iter().map(|s| vec![code(&s.scope), text(&s.description), codes(&s.plans)]).collect();
    b.push(table(&["Scope", "Description", "Plans"], rows));
    b.push(note("The catalog is the repository's (db/seed/scopes.sql); a release adds scopes."));
    respond(app, Some(ui), "Plans", &notice, b)
}

pub async fn plans(State(app): State<Arc<App>>, ui: UiOperator) -> Response {
    plans_page(&app, &ui, Notice::None).await
}

pub async fn plan_scope(State(app): State<Arc<App>>, ui: UiOperator, form: FormResult) -> Response {
    let f = match posted(&ui, form) {
        Ok(f) => f,
        Err(e) => return failed(&app, &ui, "Refused", e),
    };
    let result = async {
        ui.op.require(Can::Plans)?;
        app.writable()?;
        require_confirm(&f)?;
        let grant = match field(&f, "action") {
            "grant" => true,
            "withdraw" => false,
            other => return Err(ConsoleError::bad_request(format!("action: {} is not grant or withdraw", other))),
        };
        let at = app.business_now().await;
        let mut c = app.pool.get().await?;
        plans::set_scope(&mut c, &ui.op, at, field(&f, "plan").trim(), field(&f, "scope"), grant).await
    }
    .await;
    let notice = match result {
        Ok(s) if !s.changed => Notice::Done(format!("{} already {} {}", s.plan, if s.granted { "grants" } else { "lacks" }, s.scope), None),
        Ok(s) => Notice::Done(
            format!("{} {} {}: {} ({} tenant(s))", s.plan, if s.granted { "now grants" } else { "no longer grants" }, s.scope, s.note, s.tenants),
            s.correlation_id,
        ),
        Err(e) => Notice::Failed(e),
    };
    plans_page(&app, &ui, notice).await
}

// --- policies --------------------------------------------------------------------------------------------

pub async fn policies(State(app): State<Arc<App>>, ui: UiOperator) -> Response {
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(&app, &ui, "Policies", e),
    };
    let s = match policies::full_status(&c, app.config.repo.as_deref(), &app.gateway).await {
        Ok(s) => s,
        Err(e) => return failed(&app, &ui, "Policies", e),
    };
    let mut b = Raw::new();
    match (&s.generation, &s.gateway_error) {
        (Some(g), _) => b.push(note(&format!("The running gateway is at snapshot generation {}.", g))),
        (None, Some(e)) => b.push(note(&format!("The gateway's view is not shown: {}", e))),
        _ => {}
    }
    if let Some(e) = &s.repository_error {
        b.push(note(&format!("The repository's view is not shown: {}", e)));
    }
    let rows = s
        .bundles
        .iter()
        .map(|bs| {
            let active = match &bs.active {
                Some(a) => Raw(format!(
                    "v{} {} {}",
                    a.version,
                    badge(if a.origin == "push" { "warn" } else { "muted" }, &a.origin).0,
                    esc(&a.activated_at.map(clock::fmt).unwrap_or_default())
                )),
                None => badge("bad", "none active"),
            };
            let live = match (bs.live_version, bs.live_enforced) {
                (Some(v), Some(false)) => Raw(format!("v{} {}", v, badge("bad", "not enforced").0)),
                (Some(v), _) => text(&format!("v{}", v)),
                (None, _) => Raw("<span class=\"muted\">-</span>".to_string()),
            };
            let attention = if bs.attention.is_empty() { badge("ok", "in step") } else { text(&bs.attention.join("; ")) };
            vec![
                link(&format!("/ui/policies/{}/{}", seg(&bs.layer), seg(&bs.name)), &bs.bundle),
                active,
                text(&bs.versions.iter().map(|v| format!("v{}", v)).collect::<Vec<_>>().join(" ")),
                text(&bs.repository_latest.map(|v| format!("v{}", v)).unwrap_or_else(|| "-".into())),
                live,
                attention,
            ]
        })
        .collect();
    b.push(table(&["Bundle", "Active", "Deployed versions", "Repository", "Gateway", "Attention"], rows));
    b.push(note("Pushing and pulling bundles is gatectl's (runbook policy-deploy.md); this page only reads."));
    respond(&app, Some(&ui), "Policies", &Notice::None, b)
}

#[derive(Debug, Default, serde::Deserialize)]
pub struct VersionQuery {
    pub version: Option<i32>,
}

pub async fn policy(State(app): State<Arc<App>>, ui: UiOperator, Path((layer, name)): Path<(String, String)>, q: Result<Query<VersionQuery>, QueryRejection>) -> Response {
    let title = format!("Bundle {}/{}", layer, name);
    let version = q.ok().and_then(|Query(v)| v.version);
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(&app, &ui, &title, e),
    };
    let (history, shown) = match (policies::history(&c, &layer, &name).await, policies::show(&c, &layer, &name, version).await) {
        (Ok(h), Ok(s)) => (h, Some(s)),
        (Ok(h), Err(_)) => (h, None),
        (Err(e), _) => return failed(&app, &ui, &title, e),
    };
    let base = format!("/ui/policies/{}/{}", seg(&layer), seg(&name));
    let rows = history
        .iter()
        .map(|v| {
            vec![
                link(&format!("{}?version={}", base, v.version), &format!("v{}", v.version)),
                if v.active { badge("ok", "active") } else { text("") },
                text(&v.origin),
                text(&v.activated_at.map(clock::fmt).unwrap_or_default()),
                text(&v.activated_by),
                code(&v.sha256[..v.sha256.len().min(12)]),
            ]
        })
        .collect();
    let mut b = table(&["Version", "", "Origin", "Activated", "By", "SHA-256"], rows);
    match shown {
        Some(s) => {
            b.push(html::h2(&format!("v{} source", s.row.version)));
            b.push(Raw(format!("<pre>{}</pre>", esc(&s.source))));
        }
        None => b.push(note("No active version to show; pick a version above.")),
    }
    respond(&app, Some(&ui), &title, &Notice::None, b)
}

// --- changes --------------------------------------------------------------------------------------------

fn changes_table(list: &[changes::Recorded]) -> Raw {
    let rows = list
        .iter()
        .map(|c| {
            let f = &c.fields;
            vec![
                text(&c.at),
                text(c.tenant.as_deref().unwrap_or("-")),
                code(f.get("action").and_then(|v| v.as_str()).unwrap_or("")),
                text(f.get("target").and_then(|v| v.as_str()).unwrap_or("")),
                text(&c.detail),
                text(&c.internal),
            ]
        })
        .collect();
    table(&["At", "Tenant", "Action", "Target", "Tenant sees", "Operators see"], rows)
}

#[derive(Debug, Default, serde::Deserialize)]
pub struct TenantQuery {
    pub tenant: Option<String>,
}

pub async fn changes(State(app): State<Arc<App>>, ui: UiOperator, q: Result<Query<TenantQuery>, QueryRejection>) -> Response {
    let tenant = q.ok().and_then(|Query(t)| t.tenant).filter(|t| !t.is_empty());
    if let Some(t) = &tenant {
        if let Err(e) = crate::ids::tenant(t) {
            return failed(&app, &ui, "Console changes", e);
        }
    }
    let c = match app.pool.get().await {
        Ok(c) => c,
        Err(e) => return failed(&app, &ui, "Console changes", e),
    };
    let list = match changes::list(&c, tenant.as_deref(), 200).await {
        Ok(l) => l,
        Err(e) => return failed(&app, &ui, "Console changes", e),
    };
    let mut b = Raw(format!(
        "<form method=\"get\" action=\"/ui/changes\"><label>Tenant<input type=\"text\" name=\"tenant\" value=\"{}\"></label>\
         <button type=\"submit\">Filter</button></form>",
        esc(tenant.as_deref().unwrap_or(""))
    ));
    b.push(changes_table(&list));
    b.push(note("The newest 200 console changes, from the audit trail (kind console)."));
    respond(&app, Some(&ui), "Console changes", &Notice::None, b)
}
