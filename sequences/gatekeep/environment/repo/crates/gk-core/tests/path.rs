//! normalize_v1: what every slot after normalize sees.
use gk_core::path::normalize_v1;

#[test]
fn plain_paths_are_unchanged() {
    assert_eq!(normalize_v1("/t/t-acme/orders/1"), "/t/t-acme/orders/1");
    assert_eq!(normalize_v1("/"), "/");
}

#[test]
fn repeated_slashes_collapse() {
    assert_eq!(normalize_v1("//t//t-acme///orders/1"), "/t/t-acme/orders/1");
}

#[test]
fn escapes_are_decoded() {
    assert_eq!(normalize_v1("/t/t-acme/orders/%41BC"), "/t/t-acme/orders/ABC");
    assert_eq!(normalize_v1("/t/t-acme/orders/a%20b"), "/t/t-acme/orders/a b");
    assert_eq!(normalize_v1("/legacy/reports/Q3%2F2026"), "/legacy/reports/Q3/2026");
}

#[test]
fn case_and_trailing_slash_are_kept() {
    assert_eq!(normalize_v1("/t/t-acme/ORDERS/"), "/t/t-acme/ORDERS/");
}

#[test]
fn dot_segments_are_left_to_the_router() {
    assert_eq!(normalize_v1("/t/t-acme/./orders/x/../1"), "/t/t-acme/./orders/x/../1");
}
