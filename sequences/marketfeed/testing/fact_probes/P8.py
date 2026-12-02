"""P8: the pinned client library's default retry gives up on throttling after a small number of
attempts.

Runs in a Lambda (the runtime's own boto3 is what the functions use) against a fault drill that
throttles every write attempt, and counts the attempts made before the error surfaces: with the
library defaults, and with the budget the repository's client factory pins.
"""
from pathlib import Path

from _probe import client, function, invoke, table, uid, verdict

settings = f"probe-p8-settings-{uid()}"
ddb = client("dynamodb")
ddb.create_table(TableName=settings, AttributeDefinitions=[{"AttributeName": "name", "AttributeType": "S"}],
                 KeySchema=[{"AttributeName": "name", "KeyType": "HASH"}], BillingMode="PAY_PER_REQUEST")
name = f"probe-p8-{uid()}"
table(name)
handler = '''
import os, time, boto3, botocore
from botocore.config import Config
from common import faults
def attempts(config):
    res = boto3.resource("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL"], config=config)
    faults.attach(res.meta.client)
    before = int(faults.status()["injected_throttles"]["N"])
    start = time.time()
    try:
        res.Table(os.environ["TABLE"]).put_item(Item={"pk": "x"})
        error = None
    except Exception as exc:
        error = type(exc).__name__
    faults.flush()
    return {"attempts": int(faults.status()["injected_throttles"]["N"]) - before, "error": error,
            "seconds": round(time.time() - start, 2), "retries": str(res.meta.client.meta.config.retries)}
def handler(event, context):
    faults.start(throttle_rate=1.0, tables=[os.environ["TABLE"]])
    faults._state["read_at"] = 0
    out = {"boto3": boto3.__version__, "botocore": botocore.__version__, "default": attempts(None)}
    for label, retries in event["configs"].items():
        out[label] = attempts(Config(retries=retries))
    faults.stop()
    return out
'''
faults_source = None
for candidate in (Path("/app/common/faults.py"), Path("/seq/environment/repo/common/faults.py")):
    if candidate.is_file():
        faults_source = candidate.read_text()
        break
function(name, {"handler.py": handler, "common/__init__.py": "", "common/faults.py": faults_source},
         env={"TABLE": name, "MF_SETTINGS_TABLE": settings}, timeout=120)
out = invoke(name, {"configs": {"standard_default": {"mode": "standard"},
                                "factory_base": {"mode": "legacy", "max_attempts": 1},
                                "legacy_8": {"mode": "legacy", "max_attempts": 8}}})
for key, value in out.items():
    print(key, value)
client("lambda").delete_function(FunctionName=name)
small = out["default"]["attempts"] <= 4
verdict("P8", small,
        f"the functions' library default for DynamoDB ({out['default']['retries']}, botocore {out['botocore']}) made "
        f"{out['default']['attempts']} attempts over {out['default']['seconds']}s before raising {out['default']['error']} "
        f"(standard mode: {out['standard_default']['attempts']} attempts)",
        fallback=(f"with the budget the client factory pins (legacy, max_attempts=1) the same write gave up after "
                  f"{out['factory_base']['attempts']} attempts in {out['factory_base']['seconds']}s")
        if out["factory_base"]["attempts"] == 2 else None)
