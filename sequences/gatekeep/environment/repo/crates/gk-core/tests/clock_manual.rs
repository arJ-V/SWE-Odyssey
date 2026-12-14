//! The manual clock (ADR 0007) as the workstation and the graders run the gateway: `GK_CLOCK=manual`
//! read once at start, business time standing still until it is advanced, liveness time moving on
//! regardless. One test, because the clock is the process's and starts once.
use gk_core::clock::{self, format_rfc3339, parse_rfc3339, Millis};
use std::time::Duration;

#[test]
fn business_time_moves_only_when_advanced() {
    std::env::set_var("GK_CLOCK", "manual");
    std::env::set_var("GK_CLOCK_START", "2026-01-30T23:59:30Z");
    clock::init_from_env();
    assert!(clock::is_manual());
    let start = clock::now();
    assert_eq!(format_rfc3339(start), "2026-01-30T23:59:30Z");

    let real = clock::real();
    std::thread::sleep(Duration::from_millis(20));
    assert_eq!(clock::now(), start, "business time stands still");
    assert!(real.elapsed() >= Duration::from_millis(20), "liveness time does not");

    assert_eq!(clock::advance(Duration::from_secs(45)).map(format_rfc3339).as_deref(), Ok("2026-01-31T00:00:15Z"));
    assert_eq!(clock::advance(Duration::from_secs(86_400)).map(format_rfc3339).as_deref(), Ok("2026-02-01T00:00:15Z"));
    assert_eq!(clock::now(), Millis(parse_rfc3339("2026-02-01T00:00:15Z").unwrap()));

    // Advancing from many threads loses no step.
    let before = clock::now();
    let workers: Vec<_> = (0..8)
        .map(|_| {
            std::thread::spawn(|| {
                for _ in 0..250 {
                    let _ = clock::advance(Duration::from_millis(1));
                }
            })
        })
        .collect();
    for w in workers {
        w.join().unwrap();
    }
    assert_eq!(clock::now().since(before), Duration::from_millis(2000));

    // Starting again from the environment resets the clock; a start that does not parse falls
    // back on the default start, never on the system clock.
    std::env::set_var("GK_CLOCK_START", "not a time");
    clock::init_from_env();
    assert_eq!(format_rfc3339(clock::now()), clock::DEFAULT_START);
}
