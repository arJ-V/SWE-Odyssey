"""Shared helpers for the platform-fact probes. Run a probe in the workstation:

    devstack.py sh sequences/newsdesk -- python3 /seq/testing/fact_probes/P1.py

Each probe creates its own throwaway resources (prefix `probe-`), prints what it observed and
exits 0 when the fact holds on this emulator, 1 when it does not.
"""
import json
import os
import sys
import time
import uuid

import boto3

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
TAG = uuid.uuid4().hex[:8]


def client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, region_name="us-east-1")


def finish(fact, holds, observed):
    print(f"{fact}: {'HOLDS' if holds else 'DOES NOT HOLD'} - {observed}")
    sys.exit(0 if holds else 1)


def role(name, service):
    return client("iam").create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps({
        "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": service},
                                                "Action": "sts:AssumeRole"}]}))["Role"]["Arn"]


def iso(epoch, suffix="Z"):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + suffix
