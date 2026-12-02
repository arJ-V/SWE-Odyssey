"""P8: PutEvents reports failed entries in the response instead of raising."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

events = client("events")
bus = f"probe-p8-{suffix()}"
events.create_event_bus(Name=bus)
good = {"EventBusName": bus, "Source": "probe", "DetailType": "T", "Detail": json.dumps({"a": 1})}
cases = {
    "detail is not JSON": {**good, "Detail": "not json"},
    "no detail-type": {k: v for k, v in good.items() if k != "DetailType"},
    "unknown bus": {**good, "EventBusName": "probe-no-such-bus"},
}
found = 0
for label, entry in cases.items():
    try:
        out = events.put_events(Entries=[good, entry])
        print(f"{label}: no exception; FailedEntryCount={out['FailedEntryCount']} entries={out['Entries']}")
        found += out["FailedEntryCount"] >= 1
    except ClientError as exc:
        print(f"{label}: raised {exc.response['Error']['Code']}: {exc.response['Error']['Message'][:80]}")
events.delete_event_bus(Name=bus)
verdict(found >= 1, f"{found} of {len(cases)} bad entries were reported through FailedEntryCount without an exception")
