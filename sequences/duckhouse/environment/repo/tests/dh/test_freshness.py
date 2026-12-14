"""dh freshness over a scratch landing and close: feeds from the source YAML, lag against the business date,
gaps, the close's grace, and the warehouse against its landing."""

from __future__ import annotations

import datetime as dt
import unittest

import duckdb

import _support as s

from dh import freshness

D = dt.date


def sources(root):
    s.write(root, "models/staging/plover/_plover__sources.yml", """
        version: 2
        sources:
          - name: plover
            tables:
              - name: tickets
                config:
                  meta:
                    external_location: "read_csv('{{ env_var('DH_DROPS_ROOT') }}/plover/tickets/*/*.csv', all_varchar=true, hive_partitioning=true)"
              - name: ticket_events
                config:
                  meta:
                    external_location: "read_csv('{{ env_var('DH_DROPS_ROOT') }}/plover/ticket_events/*/*.csv', all_varchar=true, hive_partitioning=true)"
                    freshness: {warn_after_days: 5, error_after_days: 9}
        """)
    s.write(root, "models/staging/tallybird/_tallybird__sources.yml", """
        version: 2
        sources:
          - name: tallybird
            tables:
              - name: invoices
                config:
                  meta:
                    external_location: "read_csv('{{ env_var('DH_DROPS_ROOT') }}/tallybird/invoices/*/*.csv', all_varchar=true, hive_partitioning=true)"
        """)
    s.write(root, "models/staging/finance_close/_finance_close__sources.yml", """
        version: 2
        sources:
          - name: finance_close
            tables:
              - name: calendar
                config:
                  meta:
                    external_location: "read_csv('{{ env_var('DH_CLOSE_ROOT') }}/calendar.csv', all_varchar=true)"
        """)


def drop(root, feed, day, text="id\n1\n"):
    s.write(root, f"drops/{feed}/dt={day}/export.csv", text)


class FreshnessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = s.tmpdir()
        self.root = self._tmp.__enter__()
        sources(self.root)
        for day in ("2025-03-01", "2025-03-02", "2025-03-04", "2025-03-05"):
            drop(self.root, "tallybird/invoices", day)
        for day in ("2025-03-01", "2025-03-02"):
            drop(self.root, "plover/tickets", day)
            drop(self.root, "plover/ticket_events", day)
        (self.root / "drops/plover/tickets/dt=2025-03-03").mkdir(parents=True)   # an empty partition is no delivery
        (self.root / "drops/plover/tickets/notes").mkdir(parents=True)
        self._env = s.env(DH_DROPS_ROOT=self.root / "drops", DH_CLOSE_ROOT=self.root / "close",
                          DH_WAREHOUSE=self.root / "warehouse.duckdb")
        self._env.__enter__()

    def tearDown(self):
        self._env.__exit__(None, None, None)
        self._tmp.__exit__(None, None, None)

    def feed(self, name):
        return next(f for f in freshness.feeds(self.root) if f.source == name)

    def test_feeds_come_from_the_declared_sources(self):
        found = {f.source: f for f in freshness.feeds(self.root)}
        self.assertEqual(sorted(found), ["finance_close.calendar", "plover.ticket_events", "plover.tickets", "tallybird.invoices"])
        self.assertEqual(found["plover.tickets"].rel, "plover/tickets")
        self.assertTrue(found["plover.tickets"].partitioned)
        self.assertFalse(found["finance_close.calendar"].partitioned)
        self.assertEqual((found["plover.ticket_events"].warn_after, found["plover.ticket_events"].error_after), (5, 9))

    def test_partitions_need_files_and_a_dt_name(self):
        self.assertEqual(freshness.partitions(self.root / "drops/plover/tickets"), [D(2025, 3, 1), D(2025, 3, 2)])

    def test_business_date_is_the_newest_invoice_drop(self):
        self.assertEqual(freshness.business_date(), D(2025, 3, 5))

    def test_gaps_are_the_days_without_a_partition(self):
        self.assertEqual(freshness.gaps([D(2025, 3, 1), D(2025, 3, 2), D(2025, 3, 5)]), [D(2025, 3, 3), D(2025, 3, 4)])
        self.assertEqual(freshness.gaps([D(2025, 3, 1)]), [])

    def test_lag_against_the_policy(self):
        as_of = D(2025, 3, 5)
        tickets = freshness.judge(self.feed("plover.tickets"), as_of)
        self.assertEqual((tickets.newest, tickets.lag, tickets.status), (D(2025, 3, 2), 3, "warn"))
        self.assertEqual(freshness.judge(self.feed("plover.tickets"), D(2025, 3, 6)).status, "error")
        self.assertEqual(freshness.judge(self.feed("plover.ticket_events"), as_of).status, "ok")
        self.assertEqual(freshness.judge(self.feed("plover.tickets"), as_of, warn_after=3).status, "ok")
        invoices = freshness.judge(self.feed("tallybird.invoices"), as_of)
        self.assertEqual((invoices.lag, invoices.missing), (0, [D(2025, 3, 3)]))

    def test_drops_after_the_as_of_day_are_not_counted(self):
        verdict = freshness.judge(self.feed("tallybird.invoices"), D(2025, 3, 3))
        self.assertEqual((verdict.newest, verdict.days, verdict.lag), (D(2025, 3, 2), 2, 1))

    def test_a_feed_with_no_partition_is_an_error(self):
        verdict = freshness.judge(self.feed("plover.tickets"), D(2025, 2, 1))
        self.assertEqual((verdict.newest, verdict.status), (None, "error"))

    def test_close_months_due_and_signed_files(self):
        s.write(self.root, "close/calendar.csv", "month,closed_on\n2025-01-01,2025-02-05\n2025-02-01,\n")
        s.write(self.root, "close/net_revenue/2025-01/signed.parquet", "x")
        status, lines = freshness.close_report(D(2025, 3, 5))
        self.assertEqual(status, "ok")
        self.assertIn("latest closed month 2025-01, closed on 2025-02-05", lines[0])
        status, lines = freshness.close_report(D(2025, 3, 20))
        self.assertEqual(status, "warn")
        self.assertIn("not closed 10+ days after the month ended: 2025-02", lines[-1])
        s.write(self.root, "close/calendar.csv", "month,closed_on\n2025-01-01,2025-02-05\n2025-02-01,2025-03-04\n")
        status, lines = freshness.close_report(D(2025, 3, 5))
        self.assertEqual(status, "error")
        self.assertIn("2 closed month(s) but 1 signed file(s)", lines[-1])

    def test_a_close_not_signed_by_the_as_of_day_does_not_count(self):
        s.write(self.root, "close/calendar.csv", "month,closed_on\n2025-02-01,2025-03-04\n")
        status, lines = freshness.close_report(D(2025, 3, 3))
        self.assertEqual(status, "ok")
        self.assertIn("no month closed yet", lines[0])

    def test_warehouse_against_its_landing(self):
        con = duckdb.connect(str(self.root / "warehouse.duckdb"))
        con.execute("create schema marts")
        con.execute("create table marts.fct_ticket_events as select date '2025-03-01' as _drop_dt, "
                    f"'{self.root}/drops/plover/ticket_events/dt=2025-03-01/export.csv' as _source_file")
        con.close()
        verdicts = [freshness.judge(self.feed("plover.ticket_events"), D(2025, 3, 5))]
        lines = freshness.caught_up(verdicts)
        self.assertIn("1 day(s) behind", lines[0])

    def test_run_exit_codes(self):
        s.write(self.root, "close/calendar.csv", "month,closed_on\n2025-01-01,2025-02-05\n")
        s.write(self.root, "close/net_revenue/2025-01/signed.parquet", "x")
        with s.captured() as out:
            self.assertEqual(freshness.run(None, None, False, None, None, repo=self.root), 0)
        self.assertIn("as of 2025-03-05 (the business date", out[0])
        self.assertIn("freshness: warn", out[0])
        with s.captured():
            self.assertEqual(freshness.run(None, None, True, None, None, repo=self.root), 1)
        with s.captured():
            self.assertEqual(freshness.run("2025-03-20", "plover.tickets", False, None, None, repo=self.root), 1)
        with s.captured() as out:
            self.assertEqual(freshness.run(None, "nope.nope", False, None, None, repo=self.root), 1)
        self.assertIn("no declared source", out[0])


if __name__ == "__main__":
    unittest.main()
