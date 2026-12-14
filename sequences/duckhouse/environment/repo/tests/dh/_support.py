"""Shared fixtures of the dh package's tests (tests/dh): a small hand-written manifest, a scratch repository
with the files the tools read, and environment overrides. No warehouse of ours, no dbt run, no network.

Run with `bin/dh test --tools` (unittest, the toolchain's interpreter) or `pytest tests/dh` where pytest is
installed; both find the same tests.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

PKG = "duckhouse"


def model(name: str, path: str, parents: list[str], **extra) -> dict:
    node = {"unique_id": f"model.{PKG}.{name}", "resource_type": "model", "name": name, "package_name": PKG,
            "original_file_path": path, "depends_on": {"nodes": parents, "macros": extra.pop("macros", [])},
            "config": extra.pop("config", {"materialized": "table"}), "columns": extra.pop("columns", {}),
            "raw_code": extra.pop("raw_code", ""), "schema": extra.pop("schema", "marts"),
            "relation_name": f'"{PKG}"."marts"."{name}"', "description": extra.pop("description", "")}
    node.update(extra)
    return node


def data_test(name: str, attached: str, kind: str | None, parents: list[str], **kwargs) -> dict:
    node = {"unique_id": f"test.{PKG}.{name}", "resource_type": "test", "name": name, "package_name": PKG,
            "original_file_path": kwargs.pop("path", "models/x/_x__models.yml"), "attached_node": attached,
            "depends_on": {"nodes": parents}, "schema": "audit", "alias": kwargs.pop("alias", name),
            "config": {"severity": kwargs.pop("severity", "ERROR")}, "column_name": kwargs.pop("column", None)}
    if kind:
        node["test_metadata"] = {"name": kind, "kwargs": kwargs}
    return node


def manifest() -> dict:
    """A slice of a project: one source, staging, two intermediates, a close, a finance mart, a movements mart
    that reads `status` from a history, an exposure, data tests and a unit test."""
    src = f"source.{PKG}.tallybird.invoices"
    stg = f"model.{PKG}.stg_tallybird__invoices"
    lines = f"model.{PKG}.int_revenue__lines"
    close = f"model.{PKG}.int_revenue__close"
    fin = f"model.{PKG}.mart_finance__revenue_monthly"
    hist = f"model.{PKG}.dim_accounts__history"
    logos = f"model.{PKG}.mart_movements__logo_months"
    churn = f"model.{PKG}.mart_movements__churned_accounts"
    exp = f"exposure.{PKG}.growth_board"
    nodes = {
        stg: model("stg_tallybird__invoices", "models/staging/tallybird/stg_tallybird__invoices.sql", [src],
                   config={"materialized": "view"}, schema="staging"),
        lines: model("int_revenue__lines", "models/intermediate/int_revenue__lines.sql", [stg],
                     columns={"amount_usd": {"name": "amount_usd", "data_type": "decimal(18,2)", "description": "USD."}},
                     schema="intermediate"),
        close: model("int_revenue__close", "models/intermediate/int_revenue__close.sql", [], schema="intermediate"),
        fin: model("mart_finance__revenue_monthly", "models/marts/finance/mart_finance__revenue_monthly.sql", [lines, close],
                   config={"materialized": "table", "contract": {"enforced": True}, "meta": {"grain": ["month", "account_id"]}},
                   patch_path=f"{PKG}://models/marts/finance/_finance__models.yml",
                   columns={"month": {"name": "month", "data_type": "date", "description": "The month."},
                            "net_revenue_usd": {"name": "net_revenue_usd", "data_type": "decimal(18,2)", "description": "Net."}},
                   description="Finance's monthly net revenue."),
        hist: model("dim_accounts__history", "models/marts/core/dim_accounts__history.sql", [],
                    columns={"valid_from": {"name": "valid_from"}, "valid_to": {"name": "valid_to"}, "status": {"name": "status"}}),
        logos: model("mart_movements__logo_months", "models/marts/movements/mart_movements__logo_months.sql", [hist, fin],
                     raw_code="select account_id,\n    -- status is read below\n    history.status = 'active' as paying\nfrom h"),
        churn: model("mart_movements__churned_accounts", "models/marts/movements/mart_movements__churned_accounts.sql", [logos],
                     raw_code="select account_id, paying from logos"),
        f"test.{PKG}.dh_grain_fin": data_test("dh_grain_fin", fin, "dh_grain", [fin], columns=["month", "account_id"]),
        f"test.{PKG}.not_null_fin_month": data_test("not_null_fin_month", fin, "not_null", [fin], column="month"),
        f"test.{PKG}.dh_close_reconciles_fin": data_test("dh_close_reconciles_fin", fin, "dh_close_reconciles", [fin]),
        f"test.{PKG}.assert_logos_balance": data_test("assert_logos_balance", "", None, [logos],
                                                         path="tests/movements/assert_logos_balance.sql"),
    }
    sources = {src: {"unique_id": src, "resource_type": "source", "source_name": "tallybird", "name": "invoices",
                     "original_file_path": "models/staging/tallybird/_tallybird__sources.yml", "package_name": PKG,
                     "meta": {"external_location": "read_csv('/srv/drops/tallybird/invoices/*/*.csv')"},
                     "columns": {"invoice_id": {"name": "invoice_id", "meta": {"kind": "id"}},
                                 "issued_at": {"name": "issued_at", "meta": {"kind": "vendor_ts", "clock": "tallybird_local"}}},
                     "depends_on": {"nodes": []}}}
    exposures = {exp: {"unique_id": exp, "resource_type": "exposure", "name": "growth_board", "type": "dashboard",
                       "owner": {"email": "finance-data@duckhouse.invalid"}, "package_name": PKG,
                       "original_file_path": "models/marts/movements/_movements__exposures.yml",
                       "depends_on": {"nodes": [logos]}, "meta": {"columns": ["mart_movements__logo_months.paying"]}}}
    unit_tests = {f"unit_test.{PKG}.mart_finance__revenue_monthly.serves_signed": {
        "unique_id": f"unit_test.{PKG}.mart_finance__revenue_monthly.serves_signed", "resource_type": "unit_test",
        "name": "serves_signed", "model": "mart_finance__revenue_monthly", "description": "Closed months are signed.",
        "original_file_path": "models/quality/_quality_revenue__unit_tests.yml", "depends_on": {"nodes": [fin]}}}
    macros = {f"macro.{PKG}.dh_minor_to_usd": {"name": "dh_minor_to_usd", "original_file_path": "macros/dh_minor_to_usd.sql"}}
    nodes[lines]["depends_on"]["macros"] = [f"macro.{PKG}.dh_minor_to_usd"]
    return {"nodes": nodes, "sources": sources, "exposures": exposures, "unit_tests": unit_tests, "macros": macros}


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"))
    return path


def scratch_repo(root: Path, with_manifest: bool = True) -> Path:
    """A repository holding what the tools read besides the manifest: exports, ducklint.toml, two ADRs."""
    write(root, "exports/growth_pack.yml", """
        name: growth_pack
        owner: finance-data@duckhouse.invalid
        format: csv
        path: board/growth_pack
        sections:
          - name: logos
            model: mart_movements__logo_months
            key: [account_id]
            columns: {account_id: varchar, paying: boolean}
          - name: revenue
            model: mart_finance__revenue_monthly
            columns: [month, net_revenue_usd]
        """)
    write(root, "ducklint.toml", """
        [[exemptions]]
        rule = "H4-metric"
        object = "mart_finance__revenue_monthly.net_revenue_usd"
        ticket = "DATA-1"
        owner = "finance-data@duckhouse.invalid"
        expires = "2030-01-01"
        reason = "a test"
        """)
    write(root, "docs/adr/0001-layers-and-naming.md", "# ADR 0001: Layers and naming\n")
    write(root, "docs/adr/0005-month-end-close.md", "# ADR 0005: Month-end close\n")
    if with_manifest:
        write(root, ".dh/target/manifest.json", json.dumps(manifest()))
    return root


@contextlib.contextmanager
def env(**values):
    with mock.patch.dict(os.environ, {k: str(v) for k, v in values.items()}):
        yield


@contextlib.contextmanager
def tmpdir():
    with tempfile.TemporaryDirectory(prefix="dh-test-") as name:
        yield Path(name)


@contextlib.contextmanager
def captured():
    """stdout as a list of one string, filled when the block ends."""
    import io
    out = io.StringIO()
    box: list[str] = []
    with contextlib.redirect_stdout(out):
        yield box
    box.append(out.getvalue())
