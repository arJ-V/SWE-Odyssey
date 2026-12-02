"""P1: a Kinesis-triggered Lambda that raises gets the whole batch again and holds up its shard."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

import uuid as _uuid
STREAM, FN, LOG = f"probe-p1-{_uuid.uuid4().hex[:6]}", "probe-p1-fn", "probe-p1-log"
kin, lam, ddb = p.client("kinesis"), p.client("lambda"), p.client("dynamodb")
try:
    kin.create_stream(StreamName=STREAM, ShardCount=1)
    kin.get_waiter("stream_exists").wait(StreamName=STREAM, WaiterConfig={"Delay": 1})
    arn = kin.describe_stream_summary(StreamName=STREAM)["StreamDescriptionSummary"]["StreamARN"]
    p.table(LOG)
    p.function(FN, p.LOGGER, {"LOG_TABLE": LOG})
    uuid = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=arn, StartingPosition="TRIM_HORIZON",
                                           BatchSize=10)["UUID"]
    p.mapping_enabled(uuid)
    kin.put_records(StreamName=STREAM, Records=[{"Data": d.encode(), "PartitionKey": "k"} for d in ("a", "poison", "b")])
    p.wait(lambda: len(p.invocations(LOG)) >= 3, 60)
    kin.put_record(StreamName=STREAM, Data=b"c", PartitionKey="k")
    time.sleep(8)
    before = p.invocations(LOG)
    p.say("invocations while the poison record fails:", before)
    retried_whole = len(before) >= 3 and all(batch[:3] == ["a", "poison", "b"] for batch in before)
    # LocalStack may append records that arrived later to the retried batch; what matters is that
    # nothing after the failing batch is delivered on its own.
    held = not any(batch and batch[0] == "c" for batch in before)
    ddb.put_item(TableName=LOG, Item={"PK": {"S": "ALLOW"}})
    done = p.wait(lambda: any("c" in batch for batch in p.invocations(LOG)[len(before):]) or
                  any("c" in batch for batch in p.invocations(LOG) if batch[:1] == ["c"]), 60)
    after = p.invocations(LOG)
    p.say("after the function stops raising:", after[len(before):])
    released = any("c" in batch for batch in after[len(before):])
    p.finish(retried_whole and held and released,
             f"{len(before)} attempts of the same batch in the first seconds, later record held={held}, "
             f"delivered after the function succeeded={released}")
finally:
    p.drop_function(FN)
    p.drop_table(LOG)
    try:
        kin.delete_stream(StreamName=STREAM)
    except Exception:
        pass
