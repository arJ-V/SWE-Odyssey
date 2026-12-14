"""Tenant exports: the bucket mv-exports, the function mv-export and the state machine ExportMachine.

Deploys after delivery_api: an export reads files through the delivery function. Exports are kept
KEEP_DAYS days and then expire. See docs/adr/0018-export.md and docs/runbooks/export.md.
"""

import json

import support

ORDER = 77
FUNCTION = "mv-export"
MACHINE = "ExportMachine"
BUCKET = "mv-exports"
KEEP_DAYS = 21
SERVICE = support.REPO / "services" / "export"


def definition(function_arn: str) -> dict:
    text = (SERVICE / "machine.asl.json").read_text()
    return json.loads(text.replace("${ExportFunctionArn}", function_arn))


def lifecycle() -> dict:
    return {"Rules": [{"ID": "exports-expire", "Status": "Enabled", "Filter": {"Prefix": "exports/"},
                       "Expiration": {"Days": KEEP_DAYS},
                       "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]}


def deploy():
    support.ensure_bucket(BUCKET)
    support.client("s3").put_bucket_lifecycle_configuration(Bucket=BUCKET, LifecycleConfiguration=lifecycle())
    role = support.ensure_function_role("mv-export-role")
    function_arn = support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(SERVICE),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=300, memory=1024)
    machine_role = support.ensure_role("mv-export-machine-role", support.service_trust("states.amazonaws.com"),
                                       inline={"access": support.policy_document("mv-export-machine-role")})
    support.ensure_state_machine(MACHINE, definition(function_arn), machine_role)
