"""P5: a Map state fails as a whole when one iteration fails unless the iterator catches the error."""
from _probe import RUN, finish, function, machine, run_execution

SOURCE = '''
def handler(event, context):
    if event.get("kind") == "bad":
        raise RuntimeError("boom")
    return {"kind": event.get("kind"), "status": "ok"}
'''
fn = function("probe-p5", SOURCE)


def definition(catch: bool) -> dict:
    task = {"Type": "Task", "Resource": fn, "End": True}
    states = {"One": task}
    if catch:
        task["Catch"] = [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Failed"}]
        states["Failed"] = {"Type": "Pass", "Parameters": {"kind.$": "$.kind", "status": "failed"}, "End": True}
    return {"StartAt": "Fan", "States": {"Fan": {
        "Type": "Map", "ItemsPath": "$.kinds", "MaxConcurrency": 1, "ItemSelector": {"kind.$": "$$.Map.Item.Value"},
        "ItemProcessor": {"ProcessorConfig": {"Mode": "INLINE"}, "StartAt": "One", "States": states}, "End": True}}}


plain = run_execution(machine(f"probe-p5-plain-{RUN}", definition(False)), "run", {"kinds": ["a", "bad", "b"]})
caught = run_execution(machine(f"probe-p5-catch-{RUN}", definition(True)), "run", {"kinds": ["a", "bad", "b"]})
print("without catch:", plain["status"], plain.get("error"))
print("with catch:", caught["status"], caught.get("output"))
finish(plain["status"] == "FAILED" and caught["status"] == "SUCCEEDED" and '"failed"' in (caught.get("output") or ""),
       f"without a catch the execution is {plain['status']} ({plain.get('error')}); with a catch in the iterator it is "
       f"{caught['status']} with a per-item status")
