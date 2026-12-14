"""Processor files: ll-processor-files on the processor's report bucket (docs/adr/0017-processor-integration.md).

The processor's settlement reports (`reports/`), fee reports (`fees/`) and dispute reports
(`disputes/`) each notify the function (docs/runbooks/processor-files.md). Its tables: the base's
`processor_recon`, and `processor_files` (the file log), `processor_fees`, `processor_disputes` and
`processor_exceptions` (ll-risk-rules reads the last two).
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, allow_invoke, ensure_bucket,
                     ensure_bucket_notification, ensure_function, ensure_role, ensure_table, log, package_service,
                     role_policy)

ORDER = 79

FUNCTION = "ll-processor-files"
ROLE = "ll-processor-files-role"
BUCKET = "ll-processor-inbound"
PREFIXES = ("reports/", "fees/", "disputes/")
TABLES = (("processor_files", "file", None), ("processor_fees", "charge_id", None),
          ("processor_disputes", "dispute_id", None), ("processor_exceptions", "exception_id", None))


def deploy() -> None:
    ensure_bucket(BUCKET)
    for name, key, indexes in TABLES:
        ensure_table(name, key, indexes=indexes)
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "processor_files"),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=120, memory=256)
    allow_invoke(FUNCTION, "s3.amazonaws.com", f"arn:aws:s3:::{BUCKET}", "s3-processor-reports")
    ensure_bucket_notification(BUCKET, {"LambdaFunctionConfigurations": [{
        "Id": f"processor-{prefix.rstrip('/')}", "LambdaFunctionArn": function_arn, "Events": ["s3:ObjectCreated:*"],
        "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": prefix}]}}} for prefix in PREFIXES]})
    log(f"processor files ready: s3://{BUCKET}/{{{','.join(p.rstrip('/') for p in PREFIXES)}}}/ -> {FUNCTION}")
