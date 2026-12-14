//! Against a real database (the workstation's, with the PG* settings): console writes notify the
//! gateway when they commit, and only then; revocation reaches a token's children. Slow and
//! stateful, so `#[ignore]`d: `cargo test -p gk-console -- --ignored`.
//!
//! Each test makes a throwaway tenant (`t-console-test-<pid>-<n>`) on a throwaway plan and removes
//! its rows afterwards. The audit entries its writes recorded stay: `audit.events` takes inserts
//! only (db/README.md).
use gk_console::changes::Topic;
use gk_console::credentials::{self, InventoryFilter, RevokeRequest};
use gk_console::db::Pool;
use gk_console::operators::Registry;
use gk_console::settings;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;
use tokio::sync::mpsc;
use tokio_postgres::{AsyncMessage, Client, NoTls};

static N: AtomicUsize = AtomicUsize::new(0);
/// One test at a time: each listens on the shared channel and counts what it hears.
static SERIAL: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
const AT: i64 = 1_772_442_000;

struct Fixture {
    pool: Pool,
    tenant: String,
    plan: String,
}

impl Fixture {
    async fn new() -> Fixture {
        let n = N.fetch_add(1, Ordering::SeqCst);
        let tenant = format!("t-console-test-{}-{}", std::process::id(), n);
        let plan = format!("console_test_{}_{}", std::process::id(), n);
        let pool = Pool::new("gk-console-test", 2);
        let c = pool.get().await.expect("a database (PG* settings)");
        c.batch_execute(&format!(
            "INSERT INTO gk.plan_scopes (plan, scope) SELECT '{plan}', scope FROM gk.scopes ORDER BY scope LIMIT 1; \
             INSERT INTO gk.tenants (id, name, plan) VALUES ('{tenant}', 'Console test', '{plan}');"
        ))
        .await
        .unwrap();
        drop(c);
        Fixture { pool, tenant, plan }
    }

    async fn cleanup(self) {
        let c = self.pool.get().await.unwrap();
        let t = &self.tenant;
        c.batch_execute(&format!(
            "DELETE FROM gk.tenant_settings WHERE tenant = '{t}'; DELETE FROM gk.token_children WHERE tenant = '{t}'; \
             DELETE FROM gk.tokens WHERE tenant = '{t}'; DELETE FROM gk.tenants WHERE id = '{t}'; \
             DELETE FROM gk.plan_scopes WHERE plan = '{}';",
            self.plan
        ))
        .await
        .unwrap();
    }
}

fn operator() -> gk_console::operators::Operator {
    let r = Registry::development("console-test", "gkc_console-live-test-token-000000");
    r.authenticate("gkc_console-live-test-token-000000").unwrap().clone()
}

/// `LISTEN gk_config` on a connection of its own; payloads arrive on the channel.
async fn listen() -> (Client, mpsc::UnboundedReceiver<String>) {
    let (client, mut conn) = gk_core::db::pg_config("gk-console-test-listen").connect(NoTls).await.unwrap();
    let (tx, rx) = mpsc::unbounded_channel();
    tokio::spawn(async move {
        while let Some(Ok(msg)) = std::future::poll_fn(|cx| conn.poll_message(cx)).await {
            if let AsyncMessage::Notification(n) = msg {
                if tx.send(n.payload().to_string()).is_err() {
                    break;
                }
            }
        }
    });
    client.batch_execute("LISTEN gk_config").await.unwrap();
    (client, rx)
}

async fn next(rx: &mut mpsc::UnboundedReceiver<String>, wait: Duration) -> Option<String> {
    tokio::time::timeout(wait, rx.recv()).await.ok().flatten()
}

#[tokio::test]
#[ignore]
async fn a_setting_write_notifies_on_commit() {
    let _one = SERIAL.lock().await;
    let fx = Fixture::new().await;
    let (_listener, mut rx) = listen().await;
    let op = operator();
    let mut c = fx.pool.get().await.unwrap();

    let w = settings::write(&mut c, &op, AT, &fx.tenant, "billing.invoice_day", Some("15")).await.unwrap();
    assert!(w.changed);
    assert_eq!(next(&mut rx, Duration::from_secs(2)).await.as_deref(), Some(Topic::Settings.payload()));
    let row = settings::get(&c, &fx.tenant, "billing.invoice_day").await.unwrap().unwrap();
    assert_eq!((row.value.as_str(), row.updated_at, row.updated_by.as_str()), ("15", AT, op.name.as_str()));

    // The same value again: nothing changes, nothing is recorded, nobody is told.
    let again = settings::write(&mut c, &op, AT + 60, &fx.tenant, "billing.invoice_day", Some("15")).await.unwrap();
    assert!(!again.changed);
    assert_eq!(next(&mut rx, Duration::from_millis(300)).await, None);

    // Inside a transaction that is rolled back: the row and the notification both vanish.
    {
        let tx = c.transaction().await.unwrap();
        settings::write_in(&tx, &op, AT, &fx.tenant, "billing.po_number", Some("PO-1")).await.unwrap();
        tx.rollback().await.unwrap();
    }
    assert_eq!(next(&mut rx, Duration::from_millis(300)).await, None);
    assert!(settings::get(&c, &fx.tenant, "billing.po_number").await.unwrap().is_none());

    let gone = settings::write(&mut c, &op, AT, &fx.tenant, "billing.invoice_day", None).await.unwrap();
    assert_eq!(gone.previous.as_deref(), Some("15"));
    assert_eq!(next(&mut rx, Duration::from_secs(2)).await.as_deref(), Some("settings"));

    let audit: i64 = c
        .query_one("SELECT count(*) FROM audit.events WHERE kind = 'console' AND tenant = $1", &[&fx.tenant])
        .await
        .unwrap()
        .get(0);
    assert_eq!(audit, 2, "one entry per change, none for the unchanged write or the rolled-back one");
    drop(c);
    fx.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn revoking_with_children_reaches_the_whole_chain() {
    let _one = SERIAL.lock().await;
    let fx = Fixture::new().await;
    let op = operator();
    let mut c = fx.pool.get().await.unwrap();
    let t = &fx.tenant;
    let root = format!("{}-root", t);
    c.batch_execute(&format!(
        "INSERT INTO gk.tokens (jti, tenant, sub, scopes, issued_at, exp) VALUES ('{root}', '{t}', 'test', '{{}}', {AT}, {exp}); \
         INSERT INTO gk.token_children (jti, parent_jti, tenant, exp) VALUES ('{root}-c1', '{root}', '{t}', {exp}), \
           ('{root}-c2', '{root}-c1', '{t}', {exp}), ('{root}-c3', '{root}', '{t}', {exp});",
        exp = AT + 3600
    ))
    .await
    .unwrap();

    let inv = credentials::inventory(&c, t, &InventoryFilter::default(), AT).await.unwrap();
    let c2 = inv.tokens.child(&format!("{}-c2", root)).unwrap();
    assert_eq!(c2.chain, vec![root.clone(), format!("{}-c1", root), format!("{}-c2", root)]);

    let (_listener, mut rx) = listen().await;
    let r = credentials::revoke(&mut c, &op, AT, &format!("token:{}-c1", root), &RevokeRequest { reason: "test".into(), with_children: true })
        .await
        .unwrap();
    assert_eq!(r.revoked, vec![format!("token:{}-c1", root), format!("token:{}-c2", root)]);
    assert_eq!(next(&mut rx, Duration::from_secs(2)).await.as_deref(), Some("credentials"));

    let all = credentials::inventory(&c, t, &InventoryFilter { all: true, ..Default::default() }, AT).await.unwrap();
    assert!(all.tokens.child(&format!("{}-c1", root)).unwrap().child.revoked);
    let c2 = all.tokens.child(&format!("{}-c2", root)).unwrap();
    assert!(c2.child.revoked && c2.ancestor_revoked);
    assert!(!all.tokens.child(&format!("{}-c3", root)).unwrap().child.revoked);

    let live = credentials::inventory(&c, t, &InventoryFilter::default(), AT).await.unwrap();
    assert_eq!(live.tokens.child_count(), 1, "live only: c3");

    let again = credentials::revoke(&mut c, &op, AT, &format!("token:{}-c1", root), &RevokeRequest::default()).await.unwrap_err();
    assert_eq!(again.code, "not_revocable");
    drop(c);
    fx.cleanup().await;
}
