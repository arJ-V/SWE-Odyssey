"""P7: a new stream mapping at LATEST sees nothing written before it was created.

Also measures how long after create_event_source_mapping a write is first seen.
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

TABLE, FN, LOG = "probe-p7-table", "probe-p7-fn", "probe-p7-log"
ddb, lam = p.client("dynamodb"), p.client("lambda")
try:
    desc = p.table(TABLE, stream=True)
    p.table(LOG)
    p.function(FN, p.LOGGER, {"LOG_TABLE": LOG})
    for i in range(5):
        ddb.put_item(TableName=TABLE, Item={"PK": {"S": f"before-{i}"}})
    time.sleep(2)
    created = time.monotonic()
    uuid = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=desc["LatestStreamArn"],
                                           StartingPosition="LATEST", BatchSize=10)["UUID"]
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "during-0"}})          # right after the call returned
    p.mapping_enabled(uuid)
    enabled = time.monotonic() - created
    time.sleep(3)
    ddb.put_item(TableName=TABLE, Item={"PK": {"S": "after-0"}})
    p.wait(lambda: any("INSERT:after-0" in batch for batch in p.invocations(LOG)), 45)
    time.sleep(3)
    seen = sorted({i for batch in p.invocations(LOG) for i in batch})
    p.say(f"mapping Enabled {enabled:.1f}s after create; records seen:", seen)
    before_seen = [i for i in seen if "before-" in i]
    p.say("the write made right after create_event_source_mapping returned was",
          "seen" if "INSERT:during-0" in seen else "NOT seen")
    # the same with TRIM_HORIZON, for contrast
    lam.delete_event_source_mapping(UUID=uuid)
    time.sleep(3)
    for row in p.scan(LOG):
        ddb.delete_item(TableName=LOG, Key={"PK": row["PK"]})
    uuid2 = lam.create_event_source_mapping(FunctionName=FN, EventSourceArn=desc["LatestStreamArn"],
                                            StartingPosition="TRIM_HORIZON", BatchSize=100)["UUID"]
    p.wait(lambda: any("INSERT:after-0" in batch for batch in p.invocations(LOG)), 45)
    replay = sorted({i for batch in p.invocations(LOG) for i in batch})
    p.say("a recreated mapping at TRIM_HORIZON replays:", replay)
    p.finish(not before_seen and "INSERT:after-0" in seen and len([i for i in replay if "before-" in i]) == 5,
             f"LATEST mapping saw none of the 5 earlier writes (seen: {seen}); a mapping recreated at TRIM_HORIZON "
             f"replayed all {len(replay)} records still in the stream")
finally:
    p.drop_function(FN)
    p.drop_table(LOG)
    p.drop_table(TABLE)
