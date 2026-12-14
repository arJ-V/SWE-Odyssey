# Runbook: training sets

```
bin/featctl build-train-set --labels LABELS.csv --refs REF[,REF...] --out PATH [--format parquet|csv]
```

**Labels** come from Growth's label jobs: a CSV with a header, one row per label,
`customer_id,label_time,<label columns...>`, `label_time` an ISO-8601 instant as the job wrote it.
Growth drops its weekly files in `$FEATURELY_HOME/labels/`; `tools/gen_labels.py` writes the same
format. For example:

```
customer_id,label_time,churned_30d
c_004521,2026-01-05T09:12:00-06:00,0
c_004522,2026-01-06T17:40:00-06:00,1
```

**The training set** has the label rows in the input order, `label_time` as a UTC TIMESTAMP, the
label columns, and one column per ref named `<name>__v<k>`, filled by each version's missing-value
policy (ADR 0004). Parquet by default, or CSV.

**Refs** are versions with an offline definition; `zone_orders_today@1`, online only, has none and is
refused.

Training sets are built from the offline store, so build them where the nightly jobs run (DuckDB lets
one process hold the store at a time). They go to `$FEATURELY_HOME/train/` by convention.

**Saving a training set.** A set a model will be trained on is saved, not just built
(ADR 0010):

```
bin/featctl dataset save churn_v5_train --labels labels/churn_2026w09.csv --refs REF[,REF...] --owner growth-ml
bin/featctl dataset list
bin/featctl dataset reproduce churn_v5_train      # exit 0: the same rows as when it was saved
```

The spec records the builder rule (`featurely/training/rules.py`) and what it read. A change to the
rule that picks runs is a new rule made current, never an edit of the old one: `reproduce` must keep
working for every saved dataset.
