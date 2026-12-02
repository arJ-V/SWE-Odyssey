"""Tables (infra/tables.yaml), the data operations function mf-dataops, and the seed catalogue."""

import yaml

import functions
import support

ORDER = 20


def deploy() -> None:
    tables = yaml.safe_load((support.REPO / "infra" / "tables.yaml").read_text())["tables"]
    for name, table in tables.items():
        # Streams are switched on after seeding, so that loading the catalogue into a new account
        # is not replayed to the stream's consumers.
        support.ensure_table(name, table["key"], sort=table.get("sort"))
    for name in functions.of_component("store"):
        functions.deploy(name)
    # Seed data is written by mf-dataops, not by the deploy identity. A seeded account is left alone.
    result = support.invoke("mf-dataops", {"op": "seed"})
    support.log(f"seed: {result}")
    for name, table in tables.items():
        if table.get("stream"):
            support.ensure_table(name, table["key"], sort=table.get("sort"), stream=table["stream"])
