"""P10 (found while building TF-03; not in the design's list): deleting an event source mapping that is
disabled never completes on this emulator. get_event_source_mapping says it is gone, but it stays listed
in state Deleting and keeps blocking a new mapping for the same queue and function. Enabling it first
lets the deletion finish."""
from _probe import *

sqs, lam = client("sqs"), client("lambda")
fn = f"probe-p10-{TAG}"
function(fn, "def handler(event, context):\n    return {}\n")
notes = []


def mapping(suffix):
    url = sqs.create_queue(QueueName=f"probe-p10-{TAG}-{suffix}")["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    uuid_ = lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn)["UUID"]
    wait(lambda: lam.get_event_source_mapping(UUID=uuid_)["State"] == "Enabled", 60, "mapping Enabled")
    return arn, uuid_


def listed(uuid_):
    return [m["State"] for m in lam.list_event_source_mappings(FunctionName=fn)["EventSourceMappings"] if m["UUID"] == uuid_]


def gone(uuid_, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not listed(uuid_):
            return True
        time.sleep(1)
    return False


arn, enabled = mapping("a")
lam.delete_event_source_mapping(UUID=enabled)
notes.append(f"enabled mapping deleted -> gone within 20 s: {gone(enabled, 20)}")

arn, disabled = mapping("b")
lam.update_event_source_mapping(UUID=disabled, Enabled=False)
wait(lambda: lam.get_event_source_mapping(UUID=disabled)["State"] == "Disabled", 60, "mapping Disabled")
lam.delete_event_source_mapping(UUID=disabled)
stuck = not gone(disabled, 20)
notes.append(f"disabled mapping deleted -> still there after 20 s: {stuck}"
             + (f" (listed as {listed(disabled)})" if stuck else ""))
try:
    lam.get_event_source_mapping(UUID=disabled)
    notes.append("get_event_source_mapping still finds it")
except ClientError as exc:
    notes.append(f"get_event_source_mapping -> {code(exc)}")
try:
    lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn)
    notes.append("a new mapping for the same queue can be created meanwhile")
except ClientError as exc:
    notes.append(f"a new mapping for the same queue -> {code(exc)}")

arn, careful = mapping("c")
lam.update_event_source_mapping(UUID=careful, Enabled=False)
wait(lambda: lam.get_event_source_mapping(UUID=careful)["State"] == "Disabled", 60, "mapping Disabled")
lam.update_event_source_mapping(UUID=careful, Enabled=True)
wait(lambda: lam.get_event_source_mapping(UUID=careful)["State"] == "Enabled", 60, "mapping Enabled")
lam.delete_event_source_mapping(UUID=careful)
ok = gone(careful, 20)
notes.append(f"disabled, enabled again, then deleted -> gone within 20 s: {ok}")
if stuck and ok:
    holds("P10", "; ".join(notes))
fails("P10", "; ".join(notes))
