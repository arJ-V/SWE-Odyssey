"""P25: the manifest of `dbt parse` carries, as data, what ducklint reads: each model's raw SQL, path,
materialization, on_schema_change and contract; meta from YAML (config.meta); columns with data_type and
description; generic tests with their arguments, severity and where; exposures with depends_on and
meta.columns; sources with their meta.external_location; every macro with its package (dbt's and
dbt-duckdb's included, for H1-overrides); and parsing needs no warehouse. Also: properties written the
dbt 1.11 way (meta under config, test arguments under arguments) parse without deprecation warnings."""
import json

from _common import Checks, DbtProject

c = Checks("P25")
files = {
    "models/staging/v/_src.yml": """\
        sources:
          - name: v
            tables:
              - name: feed
                config:
                  meta:
                    external_location: "read_csv('{{ env_var('DH_DROPS_ROOT', '/nowhere') }}/v/*.csv', all_varchar=true)"
                columns:
                  - name: seats
                    config:
                      meta: {kind: int, sentinels: int}
        """,
    "models/staging/v/stg_v__feed.sql": "select seats from {{ source('v', 'feed') }}",
    "models/marts/f.sql": "{{ config(materialized='incremental', on_schema_change='fail') }}\nselect 1::decimal(18,2) as amount_usd",
    "models/marts/_m.yml": """\
        models:
          - name: f
            description: a fact
            config:
              contract: {enforced: true}
              meta:
                grain: [amount_usd]
            columns:
              - name: amount_usd
                description: money
                data_type: decimal(18,2)
            data_tests:
              - dh_grain:
                  arguments:
                    columns: [amount_usd]
                  config:
                    severity: error
          - name: stg_v__feed
            config:
              meta: {grain: [seats]}
        exposures:
          - name: board
            type: dashboard
            owner: {name: Finance, email: finance@duckhouse.invalid}
            depends_on: [ref('f')]
            config:
              meta:
                columns: [amount_usd]
        """,
    "tests/generic/dh_grain.sql": "{% test dh_grain(model, columns) %}select 1 from {{ model }} where false{% endtest %}",
}
p = DbtProject(files)
done = p.dbt("parse", env={"DH_DROPS_ROOT": "/srv/drops"})
c.check(done.returncode == 0, f"parse exit {done.returncode}")
c.check("eprecat" not in done.stdout, "no deprecation warning: "
        + ("; ".join(l.strip()[:140] for l in done.stdout.splitlines() if "eprecat" in l)[:400] or "none"))
c.check(not p.warehouse.exists(), "no warehouse file")
m = json.loads((p.dir / "target" / "manifest.json").read_text())
f = m["nodes"]["model.probe.f"]
c.check("select 1::decimal" in f["raw_code"] and f["original_file_path"] == "models/marts/f.sql", "raw_code and path")
c.check(f["config"]["materialized"] == "incremental" and f["config"]["on_schema_change"] == "fail"
        and f["config"]["contract"]["enforced"] is True, f"config: {f['config']['materialized']}, "
        f"{f['config']['on_schema_change']}, contract {f['config']['contract']}")
c.check(f["config"]["meta"].get("grain") == ["amount_usd"], f"config.meta: {f['config']['meta']}; node meta: {f.get('meta')}")
col = f["columns"]["amount_usd"]
c.check(col["data_type"] == "decimal(18,2)" and col["description"] == "money", f"column: {col['data_type']}, {col['description']}")
tests = [n for n in m["nodes"].values() if n["resource_type"] == "test"]
t = tests[0] if tests else {}
c.check(t.get("test_metadata", {}).get("name") == "dh_grain" and t["test_metadata"]["kwargs"].get("columns") == ["amount_usd"]
        and t["config"]["severity"].lower() == "error" and t["config"].get("where") is None and t.get("attached_node") == "model.probe.f",
        f"test: {t.get('test_metadata')}, severity {t.get('config', {}).get('severity')}, attached {t.get('attached_node')}")
e = m["exposures"]["exposure.probe.board"]
c.check(e["depends_on"]["nodes"] == ["model.probe.f"] and e["config"]["meta"].get("columns") == ["amount_usd"],
        f"exposure: depends_on {e['depends_on']['nodes']}, meta {e['config'].get('meta')}")
s = m["sources"]["source.probe.v.feed"]
loc = (s.get("config", {}).get("meta") or s.get("meta") or {}).get("external_location")
c.check(loc == "read_csv('/srv/drops/v/*.csv', all_varchar=true)", f"source external_location rendered at parse: {loc}")
c.check((s["columns"]["seats"].get("config", {}).get("meta") or s["columns"]["seats"].get("meta")) == {"kind": "int", "sentinels": "int"},
        f"source column meta: {s['columns']['seats'].get('config', {}).get('meta')}")
pk = {}
for macro in m["macros"].values():
    pk.setdefault(macro["package_name"], 0)
    pk[macro["package_name"]] += 1
c.check(pk.get("dbt", 0) > 100 and pk.get("dbt_duckdb", 0) > 10,
        f"macros by package: {pk}")
names = {mm["name"] for mm in m["macros"].values() if mm["package_name"] == "dbt_duckdb"}
c.check("materialization_incremental_duckdb" in names and "duckdb__get_delete_insert_merge_sql" in names
        or "materialization_incremental_duckdb" in names, "dbt-duckdb's incremental materialization is a macro of the manifest")
p.cleanup()
c.done()
