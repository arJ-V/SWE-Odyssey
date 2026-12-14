import pytest

from featurely import policy
from featurely.registry import Version


def version(**overrides):
    base = dict(name="f", version=1, entity="customer", view="customer_core", owner="x", status="published",
                dtype="int", mode="batch", window="30d", online=True, ttl="48h", policy="zero", fill_value=None,
                sql="features/f/v1.sql", stream=None)
    base.update(overrides)
    return Version(**base)


def test_fill_by_policy():
    assert policy.fill(version(), None) == 0
    assert policy.fill(version(dtype="float64"), None) == 0.0
    assert policy.fill(version(policy="null"), None) is None
    assert policy.fill(version(dtype="float64", policy="constant", fill_value=4150.0), None) == 4150.0
    assert policy.fill(version(), 7) == 7


def test_sql_fill():
    assert policy.sql_fill(version(policy="null"), "s.value") == "s.value"
    assert policy.sql_fill(version(), "s.value").startswith("coalesce(s.value, ")


def test_unknown_policy():
    with pytest.raises(ValueError):
        policy.fill(version(policy="median"), None)
