# Runbook: the archive

```sh
aws s3 ls s3://fp-archive/raw/2026/03/09/ --recursive | head
aws s3 cp s3://fp-archive/raw/2026/03/09/14/<object> - | head -c 600
```

- Objects appear under `raw/YYYY/MM/DD/HH/` within seconds of `fp-archiver` handing a batch to
  the delivery stream.
- The daily export reads one day by prefix: `raw/YYYY/MM/DD/`.
- The deploy identity can read the bucket but not write to it or delete from it.
- `aws logs tail /aws/lambda/fp-archiver --since 10m` shows the batches.
