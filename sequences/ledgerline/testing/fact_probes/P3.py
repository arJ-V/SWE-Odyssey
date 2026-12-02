"""P3: PutEvents reports failures per entry in FailedEntryCount; it does not raise."""

from _probe import client, result, tag

events = client("events")
bus = f"probe-p3-{tag()}"
events.create_event_bus(Name=bus)
good = {"Source": "probe", "DetailType": "Probe", "Detail": '{"ok": true}', "EventBusName": bus}
cases = {
    "detail is not JSON": {"Source": "probe", "DetailType": "Probe", "Detail": "{not json", "EventBusName": bus},
    "no DetailType": {"Source": "probe", "Detail": "{}", "EventBusName": bus},
    "no Source": {"DetailType": "Probe", "Detail": "{}", "EventBusName": bus},
}
seen, holds = [], True
for name, bad in cases.items():
    try:
        response = events.put_events(Entries=[good, bad])
    except Exception as exc:  # noqa: BLE001
        seen.append(f"{name}: RAISED {type(exc).__name__}")
        holds = False
        continue
    entries = response["Entries"]
    seen.append(f"{name}: FailedEntryCount={response['FailedEntryCount']}, entry[1]={ {k: v for k, v in entries[1].items()} }")
    holds = holds and response["FailedEntryCount"] == 1 and "EventId" in entries[0] and "ErrorCode" in entries[1]
result(holds, "; ".join(seen))
