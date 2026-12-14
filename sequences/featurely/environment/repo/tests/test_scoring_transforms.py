"""Transforms of the scoring framework (ADR 0011): what each does, how specs name them, what they
refuse."""

import math

import pytest

from featurely.errors import UsageError
from featurely.scoring import transforms
from featurely.scoring.transforms import TransformError


def apply(text, value):
    return transforms.parse(text)(value, input_name="x")


def test_none_and_empty_are_the_identity():
    assert apply(None, 7) == 7
    assert apply("", 2.5) == 2.5
    assert apply("none", 0) == 0
    assert transforms.parse(None).text == "none"


def test_dollars_rounds_to_cents_as_the_export_printed_them():
    assert apply("dollars", 4150.0) == 41.5
    assert apply("dollars", 1234) == 12.34
    assert apply("dollars", 1) == 0.01
    assert apply("dollars", 0) == 0.0
    # Half a cent: the export's "%.2f" rounding, kept so scores do not move by a cent's worth.
    assert apply("dollars", 1234.5) == float(f"{1234.5 / 100:.2f}")
    assert isinstance(apply("dollars", 1200), float)


def test_cap_and_its_older_spelling():
    assert apply("cap:180", 365) == 180
    assert apply("cap:180", 12) == 12
    assert apply("cap_180", 365) == 180
    assert transforms.parse("cap_180").text == "cap:180"
    assert apply("cap:180", 179.9) == 179      # an int, as the export wrote days


def test_floor_and_clip():
    assert apply("floor:1", 0) == 1
    assert apply("floor:1", 5) == 5
    assert apply("clip:0,1", 1.7) == 1.0
    assert apply("clip:0,1", -3) == 0.0
    assert apply("clip:-1.5,2.5", 0.25) == 0.25


def test_flag():
    assert [apply("flag", v) for v in (0, 1, 3, 0.0, 0.2)] == [0, 1, 1, 0, 1]
    assert apply("flag", True) == 1 and apply("flag", False) == 0


def test_log1p():
    assert apply("log1p", 0) == 0.0
    assert apply("log1p", math.e - 1) == pytest.approx(1.0)
    with pytest.raises(TransformError, match="input x: transform log1p"):
        apply("log1p", -1)


def test_bucket_takes_the_first_edge_the_value_is_below():
    edges = "bucket:1,5,20"
    assert [apply(edges, v) for v in (0, 1, 3, 5, 19.99, 20, 400)] == [0, 1, 1, 2, 2, 3, 3]
    with pytest.raises(UsageError, match="strictly increasing"):
        transforms.parse("bucket:5,1")
    with pytest.raises(UsageError, match="strictly increasing"):
        transforms.parse("bucket:1,1")


def test_zscore_and_per_day():
    assert apply("zscore:10,2", 14) == 2.0
    assert apply("per_day:30", 15) == 0.5
    with pytest.raises(UsageError, match="standard deviation"):
        transforms.parse("zscore:0,0")
    with pytest.raises(UsageError, match="above 0"):
        transforms.parse("per_day:0")


def test_canonical_text_is_what_a_spec_hash_records():
    assert transforms.parse(" cap : 180 ".replace(" ", "")).text == "cap:180"
    assert transforms.parse("clip:0.0,1").text == "clip:0,1"
    assert transforms.parse("bucket:1,5.5,20").text == "bucket:1,5.5,20"
    assert transforms.parse("zscore:2.25,0.5").text == "zscore:2.25,0.5"
    assert transforms.parse("cap:180") == transforms.parse("cap_180")
    assert transforms.parse("cap:180") != transforms.parse("cap:90")


@pytest.mark.parametrize("text, message", [
    ("cents", "unknown transform"),
    ("cap", "takes 1 argument"),
    ("cap:1,2", "takes 1 argument"),
    ("cap:1.5", "whole number"),
    ("cap:abc", "not a number"),
    ("clip:2,1", "above high"),
    ("clip:nan,1", "finite"),
    ("flag:1", "takes 0 argument"),
    ("bucket", "takes 1.. argument"),
])
def test_bad_spellings_are_refused(text, message):
    with pytest.raises(UsageError, match=message):
        transforms.parse(text)


def test_a_missing_value_is_refused_with_the_input_name():
    with pytest.raises(TransformError, match="input refunds_90d: missing value"):
        transforms.parse("none")(None, input_name="refunds_90d")


def test_a_string_is_not_a_number():
    with pytest.raises(TransformError, match="not a number"):
        apply("dollars", "41.50")


def test_describe_lists_every_transform():
    names = [name for name, _ in transforms.describe()]
    assert names == sorted(transforms.KINDS)
    assert {"dollars", "cap", "flag"} <= set(names)
