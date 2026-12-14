//! Against a database (`cargo test -p gk-audit-export -- --ignored`, with the workstation's PG*
//! variables): what the export reads for a tenant never carries the operators' `internal` text,
//! in a batch or a line. Slow tests (runbook release.md).
use gk_audit_export::format;
use gk_audit_export::source::{Pg, Source};

#[tokio::test]
#[ignore]
async fn shipped_entries_never_carry_internal() {
    let pg = Pg::new();
    let (_, highest) = pg.bounds().await.expect("a database (PG* variables)");
    let c = gk_audit_export::source::connect().await.unwrap();
    let rows = c
        .query("SELECT tenant FROM audit.events WHERE tenant IS NOT NULL AND internal <> '' GROUP BY tenant ORDER BY count(*) DESC LIMIT 3", &[])
        .await
        .unwrap();
    if rows.is_empty() {
        eprintln!("no entry with internal text; nothing to check");
        return;
    }
    for r in rows {
        let tenant: String = r.get(0);
        let entries = pg.entries(&tenant, 0, highest, 500).await.unwrap();
        assert!(!entries.is_empty());
        let ids: Vec<i64> = entries.iter().map(|e| e.id).collect();
        let internals: Vec<String> = c
            .query("SELECT internal FROM audit.events WHERE id = ANY($1) AND internal <> ''", &[&ids])
            .await
            .unwrap()
            .iter()
            .map(|r| r.get(0))
            .collect();
        for shipped in [format::lines(&entries), format::batch(&tenant, &entries)] {
            for text in &internals {
                assert!(!shipped.contains(text.as_str()), "{}: internal text {:?} shipped", tenant, text);
            }
        }
        assert!(entries.iter().all(|e| e.tenant == tenant));
        // `at` is business time in RFC 3339, the correlation id is the gateway's.
        assert!(entries.iter().all(|e| e.at.ends_with('Z') && !e.correlation_id.ends_with('Z')), "{:?}", entries.first());
    }
}
