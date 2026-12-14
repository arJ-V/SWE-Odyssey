from featurely import registry
from featurely.config import REPO


def test_every_ref_parses_and_names_its_table():
    reg = registry.load(REPO)
    for version in reg.versions():
        assert registry.parse_ref(version.ref) == (version.name, version.version)
        assert version.table == f"snap.{version.name}__v{version.version}"


def test_batch_versions_have_sql_files():
    reg = registry.load(REPO)
    for version in reg.batch():
        assert (REPO / version.sql).is_file(), version.ref


def test_id_kinds():
    reg = registry.load(REPO)
    assert reg.id_kind("customer", "c_001234") == "owner"
    assert reg.id_kind("customer", "c_001234:2") == "member"
    assert reg.id_kind("customer", "c_990001") == "test"
