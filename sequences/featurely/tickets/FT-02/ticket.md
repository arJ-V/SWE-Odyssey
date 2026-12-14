We are retraining churn on about 1,000 labels from the last 45 days, in Growth's usual label files.
Today `bin/featctl build-train-set` gives every label the customer's values from the latest run, so
the model learns from days it could not have seen.

Change it so that each row holds exactly what our online store would have served for that customer at
the label's moment, for every batch feature we serve and any mix of refs. `bin/featctl parity-check`
must judge serving by that same rule.

Keep the command line and the output format: rows in the label file's order, `label_time` as the
label's moment in UTC, the same columns and types, Parquet or CSV, and streaming features still refused
as they are today. `bin/featctl validate` must pass.
