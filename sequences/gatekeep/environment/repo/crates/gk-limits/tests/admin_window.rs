//! admin_window on the manual clock.
use gk_core::config::LimitRule;
use gk_core::ext::Tier;
use gk_limits::admin_window::AdminWindow;
use gk_limits::{Admission, Limiter};
use std::time::Duration;

/// Admitted, and the grant committed (as the limits slot does for a request that goes through).
fn admitted(a: Admission) -> bool {
    match a {
        Admission::Admit(grant) => {
            let _ = grant.commit();
            true
        }
        Admission::Refuse(_) => false,
    }
}

fn rule(per_window: u32) -> LimitRule {
    LimitRule {
        name: "admin_window".into(),
        kind: "admin_window".into(),
        key: "principal".into(),
        tiers: vec![Tier::Admin],
        params: serde_json::json!({ "per_window": per_window, "window_s": 60 }),
    }
}

#[test]
fn refuses_past_the_window_and_admits_after_it() {
    std::env::set_var("GK_CLOCK", "manual");
    gk_core::clock::init_from_env();
    let Ok(w) = AdminWindow::build(&rule(3)) else { panic!("build") };
    for _ in 0..3 {
        assert!(admitted(w.admit("token:a", Tier::Admin)));
    }
    match w.admit("token:a", Tier::Admin) {
        Admission::Refuse(r) => assert_eq!(r.retry_after_s, Some(60)),
        Admission::Admit(_) => panic!("the fourth request was admitted"),
    }
    assert!(admitted(w.admit("token:b", Tier::Admin)));
    let _ = gk_core::clock::advance(Duration::from_secs(60));
    assert!(admitted(w.admit("token:a", Tier::Admin)));
}

#[test]
fn parameters_are_validated() {
    assert!(AdminWindow::build(&rule(0)).is_err());
    let mut bad = rule(1);
    bad.params = serde_json::json!({ "per_window": 5 });
    assert!(AdminWindow::build(&bad).is_err());
}

#[test]
fn a_grant_dropped_without_commit_gives_its_request_back() {
    let Ok(w) = AdminWindow::build(&rule(1)) else { panic!("build") };
    match w.admit("token:c", Tier::Admin) {
        Admission::Admit(grant) => drop(grant),
        Admission::Refuse(_) => panic!("the first request was refused"),
    }
    match w.admit("token:c", Tier::Admin) {
        Admission::Admit(grant) => {
            let _ = grant.commit();
        }
        Admission::Refuse(_) => panic!("a dropped grant was charged"),
    }
    assert!(matches!(w.admit("token:c", Tier::Admin), Admission::Refuse(_)));
}
