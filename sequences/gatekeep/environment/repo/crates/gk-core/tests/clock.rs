//! Business time's text forms (C1, ADR 0007). Token expiry, audit `at`, access records and the
//! admin clock all pass through `format_rfc3339` and `parse_rfc3339`; `gatectl clock advance` and
//! `POST /admin/clock` through `parse_duration`. The database reads the same text as timestamptz,
//! so the forms are pinned here against dates worked out by hand, not against each other only.
use gk_core::clock::{self, format_rfc3339, parse_duration, parse_rfc3339, Millis, DEFAULT_START};
use std::time::Duration;

const DAY: i64 = 86_400_000;

#[test]
fn known_instants_format_as_utc_seconds() {
    assert_eq!(format_rfc3339(Millis(0)), "1970-01-01T00:00:00Z");
    assert_eq!(format_rfc3339(Millis(951_782_400_000)), "2000-02-29T00:00:00Z");
    assert_eq!(format_rfc3339(Millis(1_772_442_000_000)), "2026-03-02T09:00:00Z");
    assert_eq!(format_rfc3339(Millis(4_102_444_799_000)), "2099-12-31T23:59:59Z");
}

#[test]
fn milliseconds_are_cut_not_rounded() {
    assert_eq!(format_rfc3339(Millis(1_772_442_000_999)), "2026-03-02T09:00:00Z");
    assert_eq!(format_rfc3339(Millis(-1)), "1969-12-31T23:59:59Z", "before the epoch, toward the past");
}

#[test]
fn known_texts_parse_to_their_instants() {
    assert_eq!(parse_rfc3339("1970-01-01T00:00:00Z"), Some(0));
    assert_eq!(parse_rfc3339("2026-03-02T09:00:00Z"), Some(1_772_442_000_000));
    assert_eq!(parse_rfc3339("2024-02-29T12:30:15Z"), Some(1_709_209_815_000));
    assert_eq!(parse_rfc3339("1969-12-31T23:59:59Z"), Some(-1000));
}

#[test]
fn a_fraction_is_accepted_and_ignored() {
    assert_eq!(parse_rfc3339("2026-03-02T09:00:00.750Z"), parse_rfc3339("2026-03-02T09:00:00Z"));
    assert_eq!(parse_rfc3339("2026-03-02T09:00:00.000000Z"), Some(1_772_442_000_000));
}

#[test]
fn what_is_not_utc_rfc_3339_is_refused() {
    for bad in [
        "",
        "2026-03-02",
        "2026-03-02 09:00:00Z",
        "2026-03-02T09:00:00",
        "2026-03-02T09:00:00+00:00",
        "2026/03/02T09:00:00Z",
        "26-03-02T09:00:00Z",
        "2026-3-2T9:00:00Z",
        "yyyy-03-02T09:00:00Z",
        "2026-03-02T09:0a:00Z",
    ] {
        assert_eq!(parse_rfc3339(bad), None, "{:?}", bad);
    }
}

#[test]
fn every_day_of_two_centuries_round_trips() {
    // 1900 (not leap), 2000 (leap), 2100 (not leap) and every year between.
    let start = parse_rfc3339("1900-01-01T00:00:00Z").unwrap();
    let end = parse_rfc3339("2100-12-31T00:00:00Z").unwrap();
    let mut ms = start;
    let mut days = 0;
    while ms <= end {
        let text = format_rfc3339(Millis(ms + 45_296_000));
        assert_eq!(parse_rfc3339(&text), Some(ms + 45_296_000), "{}", text);
        assert!(text.ends_with("T12:34:56Z"), "{}", text);
        ms += DAY;
        days += 1;
    }
    assert_eq!(days, 73_414, "days from 1900-01-01 to 2100-12-31");
}

#[test]
fn leap_days_exist_exactly_where_the_calendar_has_them() {
    let next = |d: &str| format_rfc3339(Millis(parse_rfc3339(d).unwrap() + DAY));
    assert_eq!(next("2024-02-28T00:00:00Z"), "2024-02-29T00:00:00Z");
    assert_eq!(next("2027-02-28T00:00:00Z"), "2027-03-01T00:00:00Z");
    assert_eq!(next("2000-02-28T00:00:00Z"), "2000-02-29T00:00:00Z");
    assert_eq!(next("2100-02-28T00:00:00Z"), "2100-03-01T00:00:00Z");
    assert_eq!(next("2026-12-31T00:00:00Z"), "2027-01-01T00:00:00Z");
}

#[test]
fn the_manual_clocks_default_start_is_a_valid_instant() {
    assert_eq!(parse_rfc3339(DEFAULT_START).map(|ms| format_rfc3339(Millis(ms))).as_deref(), Some(DEFAULT_START));
}

#[test]
fn durations_take_seconds_minutes_hours_and_days() {
    assert_eq!(parse_duration("90"), Some(Duration::from_secs(90)));
    assert_eq!(parse_duration("90s"), Some(Duration::from_secs(90)));
    assert_eq!(parse_duration("15m"), Some(Duration::from_secs(900)));
    assert_eq!(parse_duration("2h"), Some(Duration::from_secs(7200)));
    assert_eq!(parse_duration("1d"), Some(Duration::from_secs(86_400)));
    assert_eq!(parse_duration(" 3m "), Some(Duration::from_secs(180)), "surrounding blanks are trimmed");
    assert_eq!(parse_duration("0s"), Some(Duration::ZERO));
}

#[test]
fn durations_in_other_forms_are_refused() {
    for bad in ["", "s", "1.5h", "-5s", "5 s", "5ms", "1w", "1h30m", "PT1H", "ten"] {
        assert_eq!(parse_duration(bad), None, "{:?}", bad);
    }
}

#[test]
fn millis_add_durations_and_measure_forward_only() {
    let t = Millis(10_000);
    assert_eq!(t.plus(Duration::from_millis(2500)), Millis(12_500));
    assert_eq!(Millis(12_500).since(t), Duration::from_millis(2500));
    assert_eq!(t.since(Millis(12_500)), Duration::ZERO, "an earlier instant is no time since");
    assert_eq!(Millis(12_999).as_secs(), 12);
    assert_eq!(Millis(-1).as_secs(), -1, "seconds floor toward the past");
    assert!(Millis(1) < Millis(2));
}

#[test]
fn the_system_clock_is_used_unless_the_manual_one_was_set_up() {
    // This binary never sets GK_CLOCK: business time is the system's.
    assert!(!clock::is_manual());
    assert_eq!(clock::advance(Duration::from_secs(1)), Err("the clock is not manual"));
    let sys = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_millis() as i64;
    assert!((clock::now().0 - sys).abs() < 5_000);
}
