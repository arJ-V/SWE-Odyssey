#!/usr/bin/env python3
"""Client for the run queue (see README.md). Needs AWS credentials in the environment.

  solq.py submit <box#> <sequence> [--model gpt62sol|opus55] [--repo ~/SWE-Odyssey]
                 [--jobs jobs/<model-dir>/<seq>] [--only exp|fresh] [--passes 1] [--retries 2]
                 [--budget-usd N --budget-group NAME] [--note ...] [--no-check]
                 (a stopped box is fine: the dispatcher starts it, preflights and stops it after)
  solq.py status            dispatcher state, current job, queue depth
  solq.py results [-n 20]   finished jobs, newest first
  solq.py cancel <job-id>   stop a waiting or running job
  solq.py pause | resume    hold the queue after the current job / release it
  solq.py key [--provider openai|anthropic]   read a key on stdin and store it in SSM (SecureString)
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import boto3

REGION = "us-east-1"
ACCOUNT = "543746797318"
QUEUE_NAME = "odyssey-sol.fifo"
BUCKET = f"odyssey-sol-results-{ACCOUNT}"
KEY_PARAMS = {"openai": "/odyssey/openai-api-key", "anthropic": "/odyssey/anthropic-api-key"}
JOBS_DIR = {"gpt62sol": "sol", "opus55": "opus55"}

os.environ.setdefault("SOLQ_QUEUE_URL", "unused")
os.environ.setdefault("SOLQ_BUCKET", BUCKET)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatcher  # noqa: E402  (shared validation and preflight)

sqs = boto3.client("sqs", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)
ec2 = boto3.client("ec2", region_name=REGION)


def queue_url():
    return sqs.get_queue_url(QueueName=QUEUE_NAME)["QueueUrl"]


def instance_for(box):
    """(instance id, state) of the one non-terminated instance with this Name tag."""
    res = ec2.describe_instances(Filters=[{"Name": "tag:Name", "Values": [box]},
                                          {"Name": "instance-state-name",
                                           "Values": ["running", "stopped", "stopping", "pending"]}])
    found = [(i["InstanceId"], i["State"]["Name"]) for r in res["Reservations"] for i in r["Instances"]]
    if len(found) != 1:
        sys.exit(f"{box}: expected one instance, found {found}")
    return found[0]


def cmd_submit(a):
    box = f"odyssey-build-{a.box}"
    iid, state = instance_for(box)
    job = {
        "id": f"{a.seq}-{dt.datetime.now().strftime('%m%d%H%M')}-{uuid.uuid4().hex[:6]}",
        "seq": a.seq, "box": box, "instance_id": iid, "repo": a.repo, "model": a.model,
        "jobs": a.jobs or f"jobs/{JOBS_DIR[a.model]}/{a.seq}", "passes": a.passes, "only": a.only,
        "max_retries": a.retries, "note": a.note or "",
        "submitted_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if a.budget_usd is not None:
        job.update(budget_usd=a.budget_usd, budget_group=a.budget_group)
    dispatcher.validate(job)  # same rules the dispatcher applies
    if a.check and state != "running":
        print(f"{box} is {state}: skipping the local preflight (the dispatcher runs it after starting the box)")
    elif a.check:
        print(f"preflight on {box} (compiles the paired tasks; ~1-3 min)...", flush=True)
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=20", box, "bash -s"],
                           input=dispatcher.PREFLIGHT.format(repo=job["repo"], seq=job["seq"], model=job["model"],
                                                             harness=dispatcher.MODELS[job["model"]]["harness"]),
                           capture_output=True, text=True, timeout=900)
        last = (r.stdout.strip().splitlines() or ["FAIL no output: " + r.stderr.strip()[:200]])[-1]
        if last != "OK":
            sys.exit(f"not submitted: {last}")
    sqs.send_message(QueueUrl=queue_url(), MessageBody=json.dumps(job),
                     MessageGroupId="sol", MessageDeduplicationId=job["id"])
    print("queued", job["id"])


def get_json(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return None


def cmd_status(a):
    print(json.dumps(get_json("status.json"), indent=2))
    attrs = sqs.get_queue_attributes(QueueUrl=queue_url(), AttributeNames=[
        "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    print(f"queued: {attrs['ApproximateNumberOfMessages']}  in flight: {attrs['ApproximateNumberOfMessagesNotVisible']}")
    for name in ("pause",):
        try:
            s3.head_object(Bucket=BUCKET, Key=f"control/{name}")
            print(f"control/{name} is set")
        except Exception:
            pass


def cmd_results(a):
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="index/"):
        keys += [o["Key"] for o in page.get("Contents", [])]
    for k in sorted(keys, reverse=True)[: a.n]:
        j = get_json(k)
        cost = f"  ${j['cost_usd']:.2f}" if j.get("cost_usd") is not None else ""
        print(f"{j['finished_at']}  {j['seq']:<11} {j.get('model') or 'gpt62sol':<9} {j['outcome']:<10} {j['id']}{cost}\n    {j['detail']}")
        for q in j.get("quarantined") or []:
            print(f"    quarantined (attempt {q['attempt']}): {', '.join(q['jobs'])}")


def cmd_cancel(a):
    s3.put_object(Bucket=BUCKET, Key=f"control/cancel-{a.id}", Body=b"cancel")
    print("cancel requested for", a.id)


def cmd_pause(a):
    s3.put_object(Bucket=BUCKET, Key="control/pause", Body=b"pause")
    print("paused: the dispatcher finishes the current job, then holds")


def cmd_resume(a):
    s3.delete_object(Bucket=BUCKET, Key="control/pause")
    print("resumed")


def cmd_key(a):
    key = sys.stdin.readline().strip()
    want = "sk-ant-" if a.provider == "anthropic" else "sk-"
    if not key.startswith(want):
        sys.exit(f"expected an {a.provider} key on stdin")
    boto3.client("ssm", region_name=REGION).put_parameter(
        Name=KEY_PARAMS[a.provider], Value=key, Type="SecureString", Overwrite=True,
        Description=f"{a.provider} key for queued paired runs")
    print("key stored in SSM", KEY_PARAMS[a.provider])


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit")
    s.add_argument("box", type=int)
    s.add_argument("seq")
    s.add_argument("--model", default="gpt62sol", choices=sorted(dispatcher.MODELS))
    s.add_argument("--repo", default="~/SWE-Odyssey")
    s.add_argument("--budget-usd", type=float)
    s.add_argument("--budget-group")
    s.add_argument("--jobs")
    s.add_argument("--only", choices=("exp", "fresh"))
    s.add_argument("--passes", type=int, default=1)
    s.add_argument("--retries", type=int, default=2)
    s.add_argument("--note")
    s.add_argument("--no-check", dest="check", action="store_false")
    sub.add_parser("status")
    r = sub.add_parser("results")
    r.add_argument("-n", type=int, default=20)
    c = sub.add_parser("cancel")
    c.add_argument("id")
    sub.add_parser("pause")
    sub.add_parser("resume")
    k = sub.add_parser("key")
    k.add_argument("--provider", choices=("openai", "anthropic"), default="openai")
    a = p.parse_args()
    globals()[f"cmd_{a.cmd}"](a)


if __name__ == "__main__":
    main()
