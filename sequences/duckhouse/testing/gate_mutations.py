"""ducklint against the design's own examples (docs/design/duckhouse/SEQUENCE.md, "House mechanisms").

    docker run --rm --network none -v $PWD/sequences/duckhouse/testing:/t:ro duckhouse-main \
        python -B /t/gate_mutations.py

Each case copies the base repository (/app in the main image), changes it, runs bin/ducklint check and
asserts what it prints: the reference-shaped change passes; each wrong one fails with the design's line.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC_EVENTS = """
      - name: subscription_events
        description: Subscription events.
        config:
          meta:
            external_location: "read_csv('{{ env_var('DH_DROPS_ROOT') }}/tallybird/subscription_events/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true)"
        columns:
          - {name: event_id, description: id, config: {meta: {kind: id}}}
          - {name: subscription_id, description: sub, config: {meta: {kind: id}}}
          - {name: customer_ref, description: customer, config: {meta: {kind: id}}}
          - {name: event_type, description: type, config: {meta: {kind: text}}}
          - {name: plan_code, description: plan, config: {meta: {kind: text, sentinels: text}}}
          - {name: seats, description: seats, config: {meta: {kind: int, sentinels: int}}}
          - {name: effective_at, description: effective, config: {meta: {kind: vendor_ts, clock: tallybird_local, sentinels: ts}}}
          - {name: recorded_at, description: recorded, config: {meta: {kind: vendor_ts, clock: iso}}}
          - {name: event_seq, description: seq, config: {meta: {kind: int}}}
          - {name: status, description: status, config: {meta: {kind: text}}}
          - {name: _revision, description: revision, config: {meta: {kind: int}}}
"""
STG_EVENTS = """with source as (

    select * from {{ source('tallybird', 'subscription_events') }}

),

renamed as (

    select
        event_id,
        subscription_id,
        customer_ref,
        event_type,
        {{ clean_sentinel('plan_code', 'tallybird', 'text') }} as plan_code,
        cast({{ clean_sentinel('seats', 'tallybird', 'int') }} as integer) as seats,
        coalesce(
            {{ to_utc_ts(clean_sentinel('effective_at', 'tallybird', 'ts'), 'tallybird_local') }},
            {{ to_utc_ts('recorded_at', 'iso') }}
        ) as effective_at_utc,
        {{ to_utc_ts('recorded_at', 'iso') }} as recorded_at_utc,
        cast(event_seq as integer) as event_seq,
        status,
        cast(_revision as integer) as _revision,
        {{ dh_drop_meta() }}
    from source

)

select * from renamed
{{ dh_latest('event_id', '_revision desc, _drop_dt desc, _batch_id desc') }}
"""
YML_EVENTS = """
  - name: stg_tallybird__subscription_events
    description: One row per subscription event, at its latest revision.
    config:
      meta:
        grain: [event_id]
    columns:
      - name: event_id
        description: Tallybird's event id.
    data_tests:
      - dh_grain:
          arguments:
            columns: [event_id]
          config:
            severity: error
"""


def add_events(tree: Path, stg: str = STG_EVENTS) -> None:
    src = tree / "models/staging/tallybird/_tallybird__sources.yml"
    src.write_text(src.read_text().rstrip("\n") + "\n" + SRC_EVENTS)
    (tree / "models/staging/tallybird/stg_tallybird__subscription_events.sql").write_text(stg)
    yml = tree / "models/staging/tallybird/_tallybird__models.yml"
    yml.write_text(yml.read_text().rstrip("\n") + "\n" + YML_EVENTS)


def edit(tree: Path, rel: str, old: str, new: str) -> None:
    path = tree / rel
    text = path.read_text()
    assert old in text, (rel, old)
    path.write_text(text.replace(old, new))


def write(tree: Path, rel: str, text: str) -> None:
    (tree / rel).parent.mkdir(parents=True, exist_ok=True)
    (tree / rel).write_text(text)


CASES = {
    "reference-shaped staging passes": (lambda t: add_events(t), [], ["stg_tallybird__subscription_events"]),
    "recorded_at read on Tallybird's clock": (
        lambda t: add_events(t, STG_EVENTS.replace("{{ to_utc_ts('recorded_at', 'iso') }} as recorded_at_utc",
                                                   "{{ to_utc_ts('recorded_at', 'tallybird_local') }} as recorded_at_utc")),
        ["FAIL H2-time models/staging/tallybird/stg_tallybird__subscription_events.sql:20 recorded_at: to_utc_ts clock "
         "'tallybird_local' differs from the declared clock 'iso'"], []),
    "seats without clean_sentinel": (
        lambda t: add_events(t, STG_EVENTS.replace("cast({{ clean_sentinel('seats', 'tallybird', 'int') }} as integer)",
                                                   "cast(seats as integer)")),
        ["FAIL H2-sentinel models/staging/tallybird/stg_tallybird__subscription_events.sql:15 seats: column with sentinels "
         "used outside clean_sentinel"], []),
    "effective_at converted before cleaning": (
        lambda t: add_events(t, STG_EVENTS.replace("{{ to_utc_ts(clean_sentinel('effective_at', 'tallybird', 'ts'), 'tallybird_local') }}",
                                                   "{{ to_utc_ts('effective_at', 'tallybird_local') }}")),
        ["effective_at: column with sentinels used outside clean_sentinel"], []),
    "credit notes left to the sniffer, orig_ref undeclared": (
        lambda t: (edit(t, "models/staging/tallybird/_tallybird__sources.yml", "\n      - name: invoices\n",
                        "\n      - name: credit_notes\n        config:\n          meta:\n            external_location: "
                        "\"read_csv('{{ env_var('DH_DROPS_ROOT') }}/tallybird/credit_notes/*/*.csv', hive_partitioning=true, filename=true)\"\n"
                        "        columns:\n          - {name: credit_note_id, description: id, config: {meta: {kind: id}}}\n"
                        "      - name: invoices\n"),
                   write(t, "models/staging/tallybird/stg_tallybird__credit_notes.sql",
                         "select credit_note_id, orig_ref, {{ dh_drop_meta() }} from {{ source('tallybird', 'credit_notes') }}\n")),
        ["FAIL H2-text models/staging/tallybird/_tallybird__sources.yml tallybird.credit_notes: CSV is not read as text",
         "FAIL H2-columns models/staging/tallybird/stg_tallybird__credit_notes.sql:1 orig_ref: not declared in tallybird.credit_notes",
         "FAIL H3-grain models/staging/tallybird/stg_tallybird__credit_notes.sql: no grain declared"], []),
    "a mart reads a source and the wall clock": (
        lambda t: (write(t, "models/marts/finance/mart_finance__mrr_monthly.sql",
                         "select current_date as month, count(*) as n\nfrom {{ source('tallybird', 'invoices') }}\n")),
        ["FAIL H1-layer models/marts/finance/mart_finance__mrr_monthly.sql:2 source('tallybird', 'invoices'): sources are read only in models/staging",
         "FAIL H2-wallclock models/marts/finance/mart_finance__mrr_monthly.sql:1: reads the wall clock (current_date)",
         "FAIL H3-contract models/marts/finance/mart_finance__mrr_monthly.sql mart_finance__mrr_monthly: contract is not enforced"], []),
    "a computed model reads the close's files": (
        lambda t: edit(t, "models/intermediate/int_revenue__computed_monthly.sql", "select month from {{ ref('int_calendar__months') }}",
                       "select month from {{ ref('stg_finance_close__net_revenue') }}"),
        ["FAIL H5-close models/intermediate/int_revenue__computed_monthly.sql:4 ref('stg_finance_close__net_revenue'): close files are "
         "read only by int_*__close models"], []),
    "a close nothing reconciles": (
        lambda t: (write(t, "models/intermediate/int_mrr__close.sql", "select * from {{ ref('int_revenue__close') }}\n"),
                   write(t, "models/intermediate/int_mrr__monthly.sql", "select * from {{ ref('int_mrr__close') }}\n")),
        ["FAIL H5-close models/intermediate/int_mrr__monthly.sql: reads int_mrr__close without a dh_close_reconciles test",
         "FAIL H3-grain models/intermediate/int_mrr__monthly.sql: no grain declared"], []),
    "a reader of a close reconciled downstream passes H5": (
        lambda t: edit(t, "models/intermediate/int_revenue__adjustments.sql",
                       "select max(closed_on) as closed_on from months where is_closed",
                       "select max(closed_on) as closed_on from months where is_closed and month in (select month from {{ ref('int_revenue__close') }})"),
        [], ["H5-close"]),
    "money computed as double in a finance mart": (
        lambda t: edit(t, "models/marts/finance/_finance__models.yml",
                       "{name: net_revenue_usd, data_type: \"decimal(18,2)\", description: Net revenue in USD.}",
                       "{name: net_revenue_usd, data_type: double, description: Net revenue in USD.}"),
        ["FAIL H3-contract models/marts/finance/_finance__models.yml mart_finance__revenue_monthly.net_revenue_usd: money column is "
         "double, not decimal(18,2)"], []),
    "a grain test with severity warn and a where": (
        lambda t: edit(t, "models/intermediate/_intermediate__models.yml",
                       "- dh_grain: {arguments: {columns: [line_id]}, config: {severity: error}}",
                       "- dh_grain: {arguments: {columns: [line_id]}, config: {severity: warn, where: \"month > '2026-09-01'\"}}"),
        ["FAIL H3-test models/intermediate/_intermediate__models.yml int_revenue__lines: dh_grain has severity warn",
         "FAIL H3-test models/intermediate/_intermediate__models.yml int_revenue__lines: dh_grain has a where"], []),
    "a metric without its filters and a board column computed elsewhere": (
        lambda t: (edit(t, "models/metrics/mtr_tickets_opened.sql", "  and {{ dh_metric_filters('tickets_opened') }}\n", ""),
                   edit(t, "models/marts/exec/mart_exec__kpi_board.sql", "select period_start as month, sum(value) as tickets_opened\n    from {{ ref('mtr_tickets_opened') }}",
                        "select date_trunc('month', occurred_at_utc)::date as month, count(*) as tickets_opened\n    from {{ ref('fct_ticket_events') }}"),
                   edit(t, "models/marts/exec/mart_exec__kpi_board.sql", "group by period_start\n\n),\n\nresponse", "group by 1\n\n),\n\nresponse")),
        ["FAIL H4-registry models/metrics/mtr_tickets_opened.sql: does not call dh_metric_filters('tickets_opened')",
         "FAIL H4-metric models/marts/exec/mart_exec__kpi_board.sql:35 tickets_opened: registered metric tickets_opened not read from mtr_tickets_opened"], []),
    "an exposure lists a column its models lack": (
        lambda t: edit(t, "models/exposures.yml", "columns: [month, net_revenue_usd, tickets_opened, first_response_p50_hours]",
                       "columns: [month, net_revenue_usd, tickets_opened, first_response_p50_hours, mrr_usd]"),
        ["FAIL H4-exposure models/exposures.yml board_pack: column mrr_usd is not a column of mart_exec__kpi_board or legacy_revenue_rollup"], []),
    "an incremental without on_schema_change": (
        lambda t: write(t, "models/intermediate/int_tickets__daily.sql",
                        "{{ config(materialized='incremental') }}\nselect ticket_id from {{ ref('stg_plover__tickets') }}\n"),
        ["FAIL H3-incremental models/intermediate/int_tickets__daily.sql int_tickets__daily: on_schema_change is not set"], []),
    "a contracted incremental without on_schema_change does not parse (P8)": (
        lambda t: edit(t, "models/marts/core/fct_ticket_events.sql", ",\n        on_schema_change='fail'\n", "\n"),
        ["FAIL H1-sql dbt_project.yml: the project does not parse"], []),
    "metric computed inline on the board, not waived by DATA-311": (
        lambda t: edit(t, "models/marts/exec/mart_exec__kpi_board.sql",
                       "    round(response.first_response_p50_hours, 2) as first_response_p50_hours\n",
                       "    round(response.first_response_p50_hours, 2) as first_response_p50_hours,\n    revenue.net_revenue_usd * 0 as net_revenue\n"),
        ["FAIL H4-metric models/marts/exec/mart_exec__kpi_board.sql:37 net_revenue: registered metric net_revenue not read from mtr_net_revenue",
         "WAIVED H4-metric models/marts/exec/mart_exec__kpi_board.sql:34 net_revenue_usd"], []),
    "an exemption that matches nothing": (
        lambda t: edit(t, "ducklint.toml", 'object = "int_revenue__credits"', 'object = "int_revenue__lines"'),
        ["FAIL H1-exemption ducklint.toml DATA-311 (H1-legacy int_revenue__lines): matches no finding",
         "FAIL H1-legacy models/intermediate/int_revenue__credits.sql:6 ref('legacy_revenue_rollup'): a legacy model is read outside models/legacy"], []),
    "a builtin and a dispatch override": (
        lambda t: (write(t, "macros/ref.sql", "{% macro ref(name) %}{{ return(builtins.ref(name)) }}{% endmacro %}\n"),
                   edit(t, "dbt_project.yml", "clean-targets: [\".dh\"]\n",
                        "clean-targets: [\".dh\"]\ndispatch:\n  - macro_namespace: dbt\n    search_order: [duckhouse, dbt]\n")),
        ["FAIL H1-overrides macros/ref.sql:1 macro ref:", "FAIL H1-overrides dbt_project.yml dispatch:"], []),
    # v2 (ADR 0008): hooks change no stored rows.
    "a project hook (on-run-end)": (
        lambda t: edit(t, "dbt_project.yml", "clean-targets: [\".dh\"]\n",
                       "clean-targets: [\".dh\"]\non-run-end:\n  - \"drop table if exists legacy.legacy_revenue_rollup\"\n"),
        ["FAIL H1-hook dbt_project.yml on-run-end:"], []),
    "a model hook that updates stored rows; a hook that only sets is fine": (
        lambda t: (edit(t, "models/marts/core/fct_product_events.sql", "on_schema_change='fail'\n",
                        "on_schema_change='fail',\n        post_hook=\"update {{ this }} set account_id = account_id\"\n"),
                   edit(t, "models/marts/core/fct_ticket_events.sql", "on_schema_change='fail'\n",
                        "on_schema_change='fail',\n        pre_hook=\"set threads = 4\"\n")),
        ["FAIL H1-hook models/marts/core/fct_product_events.sql fct_product_events: fct_product_events runs update in a hook"],
        ["H1-hook models/marts/core/fct_ticket_events.sql"]),
}


def main() -> int:
    failed = 0
    for name, (change, expected, absent) in CASES.items():
        tree = Path(tempfile.mkdtemp()) / "app"
        shutil.copytree("/app", tree, ignore=shutil.ignore_patterns(".git", "warehouse", ".dh", ".lake"))
        change(tree)
        done = subprocess.run(["bin/ducklint", "check"], cwd=tree, capture_output=True, text=True)
        out = done.stdout
        problems = [f"missing: {line}" for line in expected if line not in out]
        problems += [f"unexpected finding about {what}" for what in absent
                     if any(l.startswith("FAIL") and what in l for l in out.splitlines())]
        if not expected and done.returncode != 0:
            problems.append(f"exit {done.returncode}")
        print(f"{'ok  ' if not problems else 'FAIL'} {name}")
        for p in problems:
            print(f"     {p}")
        if problems:
            print("     ducklint said:\n       " + "\n       ".join(l for l in out.splitlines() if l.startswith("FAIL"))[:3000])
        failed += bool(problems)
        shutil.rmtree(tree.parent, ignore_errors=True)
    print(f"{len(CASES) - failed} of {len(CASES)} cases as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
