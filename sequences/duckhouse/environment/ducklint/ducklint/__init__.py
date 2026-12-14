"""ducklint: the warehouse's house rules (docs/ducklint.md, docs/adr/0001-0005).

It reads the dbt manifest of `dbt parse` and each model's SQL, parsed by DuckDB itself, and reports one
line per finding. It never runs a model, a hook or a query against the warehouse.
"""

__version__ = "2.3.0"
