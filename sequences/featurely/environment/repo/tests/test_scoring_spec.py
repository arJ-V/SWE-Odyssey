"""Input specs (ADR 0011): parsing, the checks against the registry and the consumer's declaration,
the hash a job's manifest records, and the repository's own specs."""

import datetime as dt
from pathlib import Path

import pytest
import yaml

from featurely import config, registry
from featurely.scoring import spec as spec_module
from featurely.scoring.spec import SpecError

REG = registry.load()


def sdk_spec(**changes) -> dict:
    data = {
        "name": "fixture", "source": "sdk", "entity": "customer",
        "population": {"views": ["customer_core"], "exclude_kinds": ["test"], "accounts": False},
        "inputs": [
            {"name": "basket", "ref": "customer_avg_basket_30d@1", "transform": "dollars"},
            {"name": "sessions", "ref": "customer_sessions_30d@1"},
        ],
    }
    data.update(changes)
    return data


def parsed(data: dict):
    spec = spec_module.parse(data, where="fixture.yaml")
    spec_module.check(spec, REG)
    return spec


def test_a_plain_spec():
    spec = parsed(sdk_spec())
    assert spec.names == ["basket", "sessions"]
    assert spec.refs == ["customer_avg_basket_30d@1", "customer_sessions_30d@1"]
    assert spec.input("basket").transform.text == "dollars"
    assert spec.population.views == ("customer_core",) and not spec.population.accounts


def test_refs_are_listed_once_in_input_order():
    data = sdk_spec(inputs=[
        {"name": "sessions", "ref": "customer_sessions_30d@1"},
        {"name": "active", "ref": "customer_sessions_30d@1", "transform": "flag"},
        {"name": "basket", "ref": "customer_avg_basket_30d@1"},
    ])
    assert parsed(data).refs == ["customer_sessions_30d@1", "customer_avg_basket_30d@1"]


def test_accounts_need_a_fold_rule_for_every_input():
    population = {"views": ["customer_core"], "accounts": True}
    with pytest.raises(SpecError, match="input basket: population.accounts needs a fold rule"):
        parsed(sdk_spec(population=population))
    data = sdk_spec(population=population, inputs=[
        {"name": "basket", "ref": "customer_avg_basket_30d@1", "transform": "dollars", "fold": "owner"},
        {"name": "sessions", "ref": "customer_sessions_30d@1", "fold": "sum"},
    ])
    spec = parsed(data)
    assert [i.fold for i in spec.inputs] == ["owner", "sum"]
    with pytest.raises(SpecError, match="fold rule"):
        parsed(sdk_spec(population=population, inputs=[
            {"name": "sessions", "ref": "customer_sessions_30d@1", "fold": "average"}]))


def test_a_fold_rule_without_accounts_is_refused():
    data = sdk_spec(inputs=[{"name": "sessions", "ref": "customer_sessions_30d@1", "fold": "sum"}])
    with pytest.raises(SpecError, match="folds nothing"):
        parsed(data)


@pytest.mark.parametrize("change, message", [
    ({"name": ""}, "no name"),
    ({"source": "redis"}, "source 'redis'"),
    ({"inputs": []}, "no inputs"),
    ({"inputs": [{"name": "a", "ref": "customer_sessions_30d@1"}, {"name": "a", "ref": "customer_refunds_90d@1"}]},
     "named twice"),
    ({"inputs": [{"name": "a"}]}, "names no ref"),
    ({"inputs": [{"name": "a", "ref": "customer_sessions_30d"}]}, "is not a ref"),
    ({"inputs": [{"name": "a", "ref": "customer_sessions_30d@1", "transform": "cents"}]}, "unknown transform"),
    ({"population": {"views": []}}, "names no view"),
    ({"population": {"views": ["customer_core"], "accounts": "yes"}}, "true or false"),
])
def test_structure(change, message):
    with pytest.raises(SpecError, match=message):
        spec_module.parse(sdk_spec(**change), where="fixture.yaml")


@pytest.mark.parametrize("change, message", [
    ({"inputs": [{"name": "a", "ref": "customer_sessions_30d@9"}]}, "unknown feature version"),
    ({"inputs": [{"name": "a", "ref": "zone_orders_today@1"}]}, "is a zone feature"),
    ({"inputs": [{"name": "a", "ref": "customer_days_since_last_order@1"}]}, "not served online"),
    ({"population": {"views": ["zone_demand"]}}, "is of entity zone"),
    ({"population": {"views": ["customer_everything"]}}, "unknown view"),
    ({"population": {"views": ["customer_core"], "exclude_kinds": ["staff"]}}, "unknown id kind"),
    ({"entity": "store"}, "unknown entity"),
])
def test_checks_against_the_registry(change, message):
    with pytest.raises(Exception, match=message):
        parsed(sdk_spec(**change))


def test_csv_specs():
    data = {"name": "fixture_csv", "source": "csv", "path": "reports/x/{date:%Y%m%d}.csv", "id_column": "customer_id",
            "inputs": [{"name": "refunds", "column": "refunds_90d", "type": "int"},
                       {"name": "basket", "type": "float"}]}
    spec = parsed(data)
    assert spec.input("basket").column == "basket"
    assert spec.refs == []
    assert spec.file_for(Path("/home"), dt.date(2026, 3, 2)) == Path("/home/reports/x/20260302.csv")
    with pytest.raises(SpecError, match="only {date}"):
        spec_module.parse({**data, "path": "reports/{team}/{date}.csv"})
    with pytest.raises(SpecError, match="stays inside it"):
        spec_module.parse({**data, "path": "../{date}.csv"})
    with pytest.raises(SpecError, match="takes no population"):
        spec_module.parse({**data, "population": {"views": ["customer_core"]}})
    with pytest.raises(SpecError, match="type must be one of"):
        spec_module.parse({**data, "inputs": [{"name": "a", "column": "a", "type": "str"}]})
    with pytest.raises(SpecError, match="for an sdk source"):
        spec_module.parse({**data, "inputs": [{"name": "a", "type": "int", "ref": "customer_sessions_30d@1"}]})


def test_the_hash_follows_what_the_model_is_given():
    base = parsed(sdk_spec())
    assert base.hash == parsed(sdk_spec()).hash
    assert base.hash == parsed(sdk_spec(description="other words", owner="someone")).hash
    other_transform = sdk_spec(inputs=[{"name": "basket", "ref": "customer_avg_basket_30d@1"},
                                       {"name": "sessions", "ref": "customer_sessions_30d@1"}])
    other_views = sdk_spec(population={"views": ["customer_core", "customer_refunds"]})
    other_order = sdk_spec(inputs=list(reversed(sdk_spec()["inputs"])))
    hashes = {base.hash, parsed(other_transform).hash, parsed(other_views).hash, parsed(other_order).hash}
    assert len(hashes) == 4
    # cap_180 and cap:180 are one transform, so one hash.
    a = sdk_spec(inputs=[{"name": "days", "ref": "customer_days_since_last_order@2", "transform": "cap_180"}])
    b = sdk_spec(inputs=[{"name": "days", "ref": "customer_days_since_last_order@2", "transform": "cap:180"}])
    assert parsed(a).hash == parsed(b).hash


def test_undeclared_reads():
    spec = parsed(sdk_spec())
    assert spec_module.undeclared(spec, "risk_rules", REG) == ["customer_sessions_30d@1"]
    assert spec_module.undeclared(spec, "basket_propensity", REG) == []
    with pytest.raises(SpecError, match="not declared for risk_rules"):
        spec_module.check_declared(spec, "risk_rules", REG)
    with pytest.raises(SpecError, match="is not declared in registry/consumers.yaml"):
        spec_module.undeclared(spec, "nobody_reads_this", REG)


def test_the_repository_specs_load(tmp_path):
    repo = config.REPO
    names = spec_module.names(repo)
    assert names, "no specs in models/specs"
    for name in names:
        spec = spec_module.load(repo, name)
        assert spec.name == name and spec.where == f"models/specs/{name}.yaml"


def test_a_spec_named_unlike_its_file_is_refused(tmp_path):
    (tmp_path / "models" / "specs").mkdir(parents=True)
    for part in ("registry",):
        (tmp_path / part).symlink_to(config.REPO / part)
    (tmp_path / "models" / "specs" / "one.yaml").write_text(yaml.safe_dump(sdk_spec(name="two")))
    with pytest.raises(SpecError, match="differs from the file's name"):
        spec_module.load(tmp_path, "one", REG)
    with pytest.raises(SpecError, match="no input spec 'three'.*specs: one"):
        spec_module.load(tmp_path, "three", REG)
