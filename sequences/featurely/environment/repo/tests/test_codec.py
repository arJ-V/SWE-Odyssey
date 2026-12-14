import pytest

from featurely.online import codec


@pytest.mark.parametrize("dtype,value", [("int", 12), ("int", -3), ("money", 9400), ("float64", 4150.0),
                                         ("float64", 0.1), ("bool", True), ("bool", False), ("string", "z_harbor_01")])
def test_round_trip(dtype, value):
    raw = codec.encode(value, dtype)
    assert raw[:1] == codec.TAGS[dtype]
    assert codec.decode(raw) == value


def test_missing():
    assert codec.encode(None, "int") == codec.MISSING
    assert codec.decode(codec.MISSING) is None
    assert codec.decode(None) is None


def test_every_dtype_has_a_tag():
    assert {codec.tag_for(d) for d in ("int", "float64", "money", "bool", "string")} == {"I", "F", "M", "B", "S"}
    assert codec.tag_for("decimal") is None
