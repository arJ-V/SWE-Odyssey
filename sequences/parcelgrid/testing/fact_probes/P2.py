"""P2: partial batch responses need ReportBatchItemFailures on the mapping AND a batchItemFailures answer."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

kin, lam, ddb = p.client("kinesis"), p.client("lambda"), p.client("dynamodb")
results = {}
import uuid as _uuid
RUN = _uuid.uuid4().hex[:6]
try:
    for case, response_types in (("without", []), ("with", ["ReportBatchItemFailures"])):
        stream, fn, log = f"probe-p2-{case}-{RUN}", f"probe-p2-{case}-fn", f"probe-p2-{case}-log"
        kin.create_stream(StreamName=stream, ShardCount=1)
        kin.get_waiter("stream_exists").wait(StreamName=stream, WaiterConfig={"Delay": 1})
        arn = kin.describe_stream_summary(StreamName=stream)["StreamDescriptionSummary"]["StreamARN"]
        p.table(log)
        p.function(fn, p.LOGGER, {"LOG_TABLE": log, "PARTIAL": "1"})
        args = {"FunctionResponseTypes": response_types} if response_types else {}
        uuid = lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn, StartingPosition="TRIM_HORIZON",
                                               BatchSize=10, **args)["UUID"]
        p.mapping_enabled(uuid)
        p.say(case, "mapping FunctionResponseTypes:", lam.get_event_source_mapping(UUID=uuid).get("FunctionResponseTypes"))
        kin.put_records(StreamName=stream, Records=[{"Data": d.encode(), "PartitionKey": "k"} for d in ("a", "poison", "b")])
        p.wait(lambda: len(p.invocations(log)) >= 1, 45)
        time.sleep(10)
        results[case] = p.invocations(log)
        p.say(case, "ReportBatchItemFailures ->", results[case])
    without, with_ = results["without"], results["with"]
    # Without the setting the answer is ignored: the invocation counts as a success, nothing is retried.
    ignored = len(without) == 1 and without[0] == ["a", "poison", "b"]
    # With it, the batch is retried from the failed record on (the records before it are not seen again).
    partial = len(with_) >= 2 and with_[0] == ["a", "poison", "b"] and all(b[0] == "poison" for b in with_[1:])
    # An existing mapping can be switched in place.
    fn = "probe-p2-without-fn"
    uuid = lam.list_event_source_mappings(FunctionName=fn)["EventSourceMappings"][0]["UUID"]
    lam.update_event_source_mapping(UUID=uuid, FunctionResponseTypes=["ReportBatchItemFailures"], BisectBatchOnFunctionError=True)
    time.sleep(3)
    cfg = lam.get_event_source_mapping(UUID=uuid)
    updated = cfg.get("FunctionResponseTypes") == ["ReportBatchItemFailures"] and cfg.get("BisectBatchOnFunctionError") is True
    p.say("update in place:", cfg.get("FunctionResponseTypes"), cfg.get("BisectBatchOnFunctionError"), cfg.get("State"))
    p.finish(ignored and partial and updated,
             f"without the setting: {len(without)} invocation(s), answer ignored; with it: {len(with_)} invocations, "
             f"retries start at the failed record; update_event_source_mapping sets it in place={updated}")
finally:
    for case in ("without", "with"):
        p.drop_function(f"probe-p2-{case}-fn")
        p.drop_table(f"probe-p2-{case}-log")
        try:
            kin.delete_stream(StreamName=f"probe-p2-{case}-{RUN}")
        except Exception:
            pass
