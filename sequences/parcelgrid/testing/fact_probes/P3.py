"""P3: DynamoDB stream records for TTL deletions are REMOVE events with a service principal in userIdentity.

The probe writes an item whose TTL attribute is already in the past and waits for the emulator to
delete it. LocalStack Community only deletes expired items from a background worker that is off
unless DYNAMODB_REMOVE_EXPIRED_ITEMS=1 (not set in this environment, and then hourly), or on a
DELETE to its internal endpoint /_aws/dynamodb/expired; the probe reports what each path does.
"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

TABLE, FN, LOG = "probe-p3-table", "probe-p3-fn", "probe-p3-log"
ddb, lam = p.client("dynamodb"), p.client("lambda")
try:
    desc = p.table(TABLE, stream=True, ttl="expires_at")
    p.table(LOG)
    p.function(FN, p.LOGGER, {"LOG_TABLE": LOG})
    uuid = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=desc["LatestStreamArn"],
                                           StartingPosition="TRIM_HORIZON", BatchSize=10)["UUID"]
    p.mapping_enabled(uuid)
    p.say("TTL description:", ddb.describe_time_to_live(TableName=TABLE)["TimeToLiveDescription"])
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "expired-1"}, "expires_at": {"N": str(int(time.time()) - 3600)}})
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "keeper"}, "expires_at": {"N": str(int(time.time()) + 3600)}})
    gone = p.wait(lambda: "Item" not in ddb.get_item(TableName=TABLE, Key={"PK": {"S": "expired-1"}}), 75, 3)
    p.say("expired item deleted by the emulator on its own within 75 s:", bool(gone))
    endpoint = "not tried"
    if not gone:
        # The internal endpoint, signed like any AWS request (the credential proxy needs a known key).
        import botocore.auth, botocore.awsrequest, botocore.session
        creds = botocore.session.get_session().get_credentials()
        request = botocore.awsrequest.AWSRequest(method="DELETE", url=f"{p.ENDPOINT}/_aws/dynamodb/expired")
        botocore.auth.SigV4Auth(creds, "dynamodb", p.REGION).add_auth(request)
        try:
            raw = urllib.request.Request(request.url, method="DELETE", headers=dict(request.headers))
            with urllib.request.urlopen(raw, timeout=20) as response:
                endpoint = f"{response.status} {response.read()[:200]!r}"
        except Exception as exc:  # noqa: BLE001
            endpoint = f"error {exc!r}"
        p.say("DELETE /_aws/dynamodb/expired ->", endpoint)
        gone = p.wait(lambda: "Item" not in ddb.get_item(TableName=TABLE, Key={"PK": {"S": "expired-1"}}), 10, 1)
        p.say("expired item deleted after the internal endpoint:", bool(gone))
    removes = []
    if gone:
        p.wait(lambda: any(r.get("eventName") == "REMOVE" for e in p.raw_events(LOG) for r in e["Records"]), 30)
        removes = [r for e in p.raw_events(LOG) for r in e["Records"] if r.get("eventName") == "REMOVE"]
        p.say("REMOVE records:", json.dumps([{k: r.get(k) for k in ("eventName", "userIdentity")} for r in removes]))
    service = [r for r in removes if (r.get("userIdentity") or {}).get("principalId") == "dynamodb.amazonaws.com"]
    native = bool(gone) and endpoint == "not tried" and bool(service)
    p.finish(native, f"background expiry within 75 s={endpoint == 'not tried' and bool(gone)}; internal endpoint: {endpoint}; "
                     f"REMOVE records with a service principal: {len(service)} of {len(removes)}")
finally:
    p.drop_function(FN)
    p.drop_table(LOG)
    p.drop_table(TABLE)
