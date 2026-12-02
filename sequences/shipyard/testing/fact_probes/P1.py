"""P1: after a function's code or configuration is updated it is not ready until LastUpdateStatus is
Successful; updating again before that fails."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

name = f"probe-p1-{suffix()}"
lam = make_function(name)
conflicts, in_progress, applied_anyway, windows = 0, 0, 0, []
ROUNDS = 12
for i in range(1, ROUNDS + 1):
    out = lam.update_function_code(FunctionName=name, ZipFile=zip_bytes({"handler.py": HANDLER % f"m{i}"}))
    in_progress += out.get("LastUpdateStatus") == "InProgress"
    try:
        lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": f"v{i}"}})
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceConflictException":
            raise
        conflicts += 1
        now = lam.get_function_configuration(FunctionName=name)["Environment"]["Variables"]["VALUE"]
        applied_anyway += now == f"v{i}"
    windows.append(settle(name))
# a published version taken while an update is InProgress
out = lam.update_function_code(FunctionName=name, ZipFile=zip_bytes({"handler.py": HANDLER % "last"}))
version = lam.publish_version(FunctionName=name)
captured_new = version["CodeSha256"] == out["CodeSha256"]
settle(name)
lam.delete_function(FunctionName=name)
print(f"update_function_code returned LastUpdateStatus=InProgress {in_progress}/{ROUNDS} times")
print(f"an immediate update_function_configuration raised ResourceConflictException {conflicts}/{ROUNDS} times")
print(f"  ... and the rejected configuration was nevertheless applied {applied_anyway}/{conflicts} times")
print(f"time to Successful after the pair: min {min(windows)*1000:.0f} ms, max {max(windows)*1000:.0f} ms")
print(f"publish_version during InProgress succeeded and captured the new code: {captured_new}")
verdict(in_progress == ROUNDS and conflicts >= 1,
        "updates leave the function InProgress and a second update in that window is refused with "
        "ResourceConflictException (publish_version in the window is accepted and sees the new state)")
