Analytics moved off the nightly CSV export last quarter. Retire it: the `export-csv` command, its
scheduled job, its consumer declaration and its runbook go, and the churn scorer reads its features
through the SDK like every other consumer, keeping its nightly job. Nothing that reads the export
today may change what it produces.

Scores must not change: for the same online store at the same moment,
`bin/featctl run churn_scorer --date <day>` must write exactly the scores it writes today, for exactly
the same customers, without any export having run. `bin/featctl validate` must pass.
