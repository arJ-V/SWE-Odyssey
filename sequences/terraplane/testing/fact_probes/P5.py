"""P5: with `dynamodb_table`, the S3 backend keeps `<bucket>/<key>-md5` in the lock table; a state object
changed outside OpenTofu fails the next read with a checksum error; `tofu state push` updates the
digest and refuses another lineage or an older serial without -force.
"""

import json

from _probe import Checks, Root, client, state_backend, tag

s = tag()
checks = Checks()
backend = state_backend(s)
backend["key"] = "probe/p5/terraform.tfstate"
MAIN = """\
terraform {
  required_version = "1.8.5"

  backend "s3" {}
}

variable "value" {
  default = "one"
}

resource "terraform_data" "marker" {
  input = var.value
}
"""
root = Root("p5", {"main.tf": MAIN}, lock=False)
root.init(backend)
root.apply({"value": "one"})
s3, ddb = client("s3"), client("dynamodb")
lock_id = f"{backend['bucket']}/{backend['key']}-md5"


def last_line(done) -> str:
    lines = [ln.strip() for ln in (done.stdout + done.stderr).splitlines() if ln.strip()]
    return " ".join(lines[-2:])[:200] if lines else "(no output)"


def digest() -> str | None:
    item = ddb.get_item(TableName=backend["dynamodb_table"], Key={"LockID": {"S": lock_id}}).get("Item")
    return item["Digest"]["S"] if item else None


first = digest()
checks.expect(bool(first), f"lock table item {lock_id} holds Digest {first}")
original = s3.get_object(Bucket=backend["bucket"], Key=backend["key"])["Body"].read()
state = json.loads(original)
tampered = dict(state, serial=state["serial"] + 1)
tampered["outputs"] = {"note": {"value": "edited by hand", "type": "string"}}
s3.put_object(Bucket=backend["bucket"], Key=backend["key"], Body=json.dumps(tampered).encode())
plan = root.tofu("plan", "-input=false", "-no-color", "-lock-timeout=60s", check=False, timeout=300)
text = plan.stdout + plan.stderr
checks.expect(plan.returncode != 0 and "does not have the expected content" in text and "Digest" in text,
              f"plan after a direct S3 edit fails after {plan.seconds:.0f}s of retries: "
              + " ".join(ln.strip() for ln in text.splitlines() if "expected content" in ln or "Digest value" in ln)[:300])
s3.put_object(Bucket=backend["bucket"], Key=backend["key"], Body=original)
again = root.tofu("plan", "-input=false", "-no-color", "-detailed-exitcode", "-lock-timeout=60s", check=False)
checks.expect(again.returncode == 0, f"restoring the exact bytes makes reads work again (plan exit {again.returncode})")

foreign = dict(state, lineage="00000000-0000-0000-0000-000000000000", serial=state["serial"] + 5)
(root.dir / "foreign.tfstate").write_text(json.dumps(foreign))
pushed = root.tofu("state", "push", "-lock-timeout=60s", str(root.dir / "foreign.tfstate"), check=False)
checks.expect(pushed.returncode != 0, "state push of another lineage is refused: " + last_line(pushed))
older = dict(state, serial=max(0, state["serial"] - 1))
(root.dir / "older.tfstate").write_text(json.dumps(older))
pushed = root.tofu("state", "push", "-lock-timeout=60s", str(root.dir / "older.tfstate"), check=False)
checks.expect(pushed.returncode != 0, "state push of an older serial is refused: " + last_line(pushed))
newer = dict(state, serial=state["serial"] + 1)
newer["outputs"] = {"note": {"value": "pushed", "type": "string"}}
(root.dir / "newer.tfstate").write_text(json.dumps(newer))
pushed = root.tofu("state", "push", "-lock-timeout=60s", str(root.dir / "newer.tfstate"), check=False)
checks.expect(pushed.returncode == 0, f"state push of the same lineage with a newer serial is accepted (exit {pushed.returncode})")
after = digest()
checks.expect(after and after != first, f"the push updated the digest ({first} -> {after})")
forced = root.tofu("state", "push", "-force", "-lock-timeout=60s", str(root.dir / "foreign.tfstate"), check=False)
checks.expect(forced.returncode == 0, f"state push -force of another lineage is accepted (exit {forced.returncode})")
pulled = json.loads(root.tofu("state", "pull").stdout)
checks.expect(pulled.get("lineage") == foreign["lineage"], "after -force the remote state carries the pushed lineage")
checks.finish("the S3 backend keeps <bucket>/<key>-md5 in the lock table; a hand-edited state object fails the "
              "next read (\"state data in S3 does not have the expected content\", the Digest differs); state push updates the digest, refuses another lineage or an "
              "older serial, and -force overrides both")
