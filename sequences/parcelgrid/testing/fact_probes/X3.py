"""X3 (design probe): does a batch that keeps failing on one shard hold up the stream's other shard?

Two shards, one mapping, a function that raises on the record "poison". The poison record is put
on the second shard (ExplicitHashKey); records put on the first shard afterwards should still be
delivered if shards are served independently.
"""
import os, sys, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

STREAM, FN, LOG = f"probe-x3-{uuid.uuid4().hex[:6]}", "probe-x3-fn", "probe-x3-log"
kin, lam, ddb = p.client("kinesis"), p.client("lambda"), p.client("dynamodb")
try:
    kin.create_stream(StreamName=STREAM, ShardCount=2)
    kin.get_waiter("stream_exists").wait(StreamName=STREAM, WaiterConfig={"Delay": 1})
    arn = kin.describe_stream_summary(StreamName=STREAM)["StreamDescriptionSummary"]["StreamARN"]
    p.table(LOG)
    p.function(FN, p.LOGGER, {"LOG_TABLE": LOG})
    uuid_ = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=arn, StartingPosition="TRIM_HORIZON", BatchSize=10)["UUID"]
    p.mapping_enabled(uuid_)
    first = kin.put_record(StreamName=STREAM, Data=b"before", PartitionKey="k", ExplicitHashKey="1")
    p.wait(lambda: any("before" in b for b in p.invocations(LOG)), 60)
    bad = kin.put_record(StreamName=STREAM, Data=b"poison", PartitionKey="k", ExplicitHashKey=str(2 ** 127 + 1))
    p.say("shards:", first["ShardId"], bad["ShardId"])
    p.wait(lambda: sum(1 for b in p.invocations(LOG) if "poison" in b) >= 2, 60)
    started = time.monotonic()
    kin.put_record(StreamName=STREAM, Data=b"other-shard", PartitionKey="k", ExplicitHashKey="1")
    seen = p.wait(lambda: any("other-shard" in b for b in p.invocations(LOG)), 60)
    waited = time.monotonic() - started
    batches = p.invocations(LOG)
    p.say("poison attempts:", sum(1 for b in batches if "poison" in b), "| other shard's record delivered:", bool(seen), f"after {waited:.1f}s")
    p.finish(bool(seen) and first["ShardId"] != bad["ShardId"],
             f"a failing batch on {bad['ShardId']} {'does not hold up' if seen else 'HOLDS UP'} {first['ShardId']} (waited {waited:.1f}s)")
finally:
    p.drop_function(FN)
    p.drop_table(LOG)
    try:
        kin.delete_stream(StreamName=STREAM)
    except Exception:
        pass
