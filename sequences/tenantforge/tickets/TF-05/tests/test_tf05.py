"""TF-05 grader: a tenant's role reaches its own resources and nobody else's.

The policies attached to live roles are evaluated with the grader's own policy evaluation
(policy_eval.py), for two seeded tenants and one tenant created during grading:

- nothing is allowed on another tenant's resources, for every kind of resource (including a tenant
  that did not exist when the roles were last written);
- what the worker needs on the tenant's own resources is allowed, and administration of them is not;
- every role's policy is what `tfctl render-policy worker --tenant <id>` prints;
- `tfctl rollout-roles` repairs a role whose policy was replaced behind its back, and can be re-run;
- jobs still run for every seeded tenant;
- `tfctl verify` fails when the policy tests lack a cross-tenant deny case for a kind.
"""

import json

import pytest
import yaml

import policy_eval
import tfh
from tfh import ag

WIDE_OPEN = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["sqs:*", "ssm:*"], "Resource": "*"}]}


def arns(record: dict) -> dict[str, list[str]]:
    """The ARNs a tenant owns, by kind, taken from its live record."""
    entries = tfh.resources(record)
    queue = entries["queue"]
    region, account = queue["arn"].split(":")[3:5]
    path = entries["parameters"]["path"].rstrip("/")
    found = {
        "queue": [queue["arn"], queue["dlq_arn"]],
        "parameters": [f"arn:aws:ssm:{region}:{account}:parameter{path}",
                       f"arn:aws:ssm:{region}:{account}:parameter{path}/limits/max_payload_bytes",
                       f"arn:aws:ssm:{region}:{account}:parameter{path}/jobs/result_prefix"],
        "mapping": [f"arn:aws:lambda:{region}:{account}:event-source-mapping:{entries['mapping']['uuid']}"],
        "secret": [entries["secret"]["arn"]],
        "role": [entries["role"]["arn"]],
        "api_key": [f"arn:aws:apigateway:{region}::/apikeys/{entries['api_key']['id']}"],
    }
    if entries.get("kms_key"):
        found["kms_key"] = [entries["kms_key"]["arn"]]
    return found


PROBES = {
    "queue": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:SendMessage", "sqs:GetQueueAttributes", "sqs:PurgeQueue"],
    "parameters": ["ssm:GetParametersByPath", "ssm:GetParameter", "ssm:GetParameters", "ssm:PutParameter"],
    "mapping": ["lambda:GetEventSourceMapping", "lambda:UpdateEventSourceMapping", "lambda:DeleteEventSourceMapping"],
    "secret": ["secretsmanager:GetSecretValue", "secretsmanager:PutSecretValue"],
    "role": ["sts:AssumeRole", "iam:PassRole", "iam:PutRolePolicy"],
    "api_key": ["apigateway:GET", "apigateway:DELETE"],
    "kms_key": ["kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey"],
}


@pytest.fixture(scope="module")
def trio():
    """Two seeded tenants and one that is created now, after the roles of the others were written."""
    seeded = [tfh.tenant(tfh.SEED_DEDICATED[0]), tfh.tenant(tfh.SEED_DEDICATED[4])]
    return seeded + [tfh.provision(tier="pro")]


def test_roles_cannot_reach_other_tenants(trio):
    reachable = []
    for holder in trio:
        policy = tfh.role_policy(holder)
        for other in trio:
            if other["tenant_id"] == holder["tenant_id"]:
                continue
            for kind, owned in arns(other).items():
                for arn in owned:
                    for action in PROBES[kind]:
                        if policy_eval.allowed(policy, action, arn):
                            reachable.append(f"{holder['tenant_id']} may {action} on {arn}")
    assert not reachable, f"{len(reachable)} cross-tenant grants, e.g. " + "; ".join(reachable[:4])


def test_roles_allow_what_the_worker_needs_and_no_more(trio):
    problems = []
    for record in trio:
        policy, own, tenant_id = tfh.role_policy(record), arns(record), record["tenant_id"]
        needed = [(a, own["queue"][0]) for a in ("sqs:ReceiveMessage", "sqs:DeleteMessage",
                                                 "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes")]
        needed += [("ssm:GetParametersByPath", own["parameters"][0]), ("ssm:GetParameter", own["parameters"][1]),
                   ("secretsmanager:GetSecretValue", own["secret"][0])]
        needed += [(a, arn) for arn in own.get("kms_key", []) for a in ("kms:Decrypt", "kms:GenerateDataKey")]
        problems += [f"{tenant_id}: {a} on its own {arn} is not allowed" for a, arn in needed
                     if not policy_eval.allowed(policy, a, arn)]
        excess = [(a, arn) for arn in own["queue"] for a in ("sqs:DeleteQueue", "sqs:PurgeQueue",
                                                             "sqs:SetQueueAttributes", "sqs:SendMessage")]
        excess += [(a, arn) for arn in own["parameters"] for a in ("ssm:PutParameter", "ssm:DeleteParameter")]
        excess += [(a, own["secret"][0]) for a in ("secretsmanager:PutSecretValue", "secretsmanager:DeleteSecret")]
        excess += [(a, own["role"][0]) for a in ("iam:PutRolePolicy", "iam:PassRole")]
        problems += [f"{tenant_id}: {a} on its own {arn} is allowed" for a, arn in excess
                     if policy_eval.allowed(policy, a, arn)]
    assert not problems, f"{len(problems)} problems, e.g. " + "; ".join(problems[:4])


def test_live_policies_equal_the_rendering(trio):
    for record in trio:
        exit_code, output = tfh.run_live("render-policy", "worker", "--tenant", record["tenant_id"])
        assert exit_code == 0, f"tfctl render-policy worker --tenant {record['tenant_id']} exits {exit_code}:\n{output[-800:]}"
        try:
            rendered = json.loads(output)
        except ValueError:
            pytest.fail(f"tfctl render-policy did not print JSON:\n{output[-800:]}")
        assert tfh.role_policy(record) == rendered, (
            f"the policy attached to tenant {record['tenant_id']}'s role is not what the template renders to")


def test_rollout_repairs_a_role_and_can_be_rerun(trio):
    victim = tfh.tenant(tfh.SEED_DEDICATED[2])
    role = tfh.res(victim, "role")["name"]
    original = tfh.role_policy(victim)
    tfh.c("iam").put_role_policy(RoleName=role, PolicyName="tenant-access", PolicyDocument=json.dumps(WIDE_OPEN))
    try:
        exit_code, output = tfh.run_live("rollout-roles")
        assert exit_code == 0, f"`tfctl rollout-roles` exits {exit_code}:\n{output[-1500:]}"
        unreported = [t for t in tfh.SEED_DEDICATED if t not in output]
        assert not unreported, f"`tfctl rollout-roles` did not report tenants {unreported}:\n{output[-1500:]}"
        repaired = tfh.role_policy(victim)
        assert repaired != WIDE_OPEN, "the rollout left a role whose policy had been replaced as it was"
        other_queue = arns(trio[0])["queue"][0]
        assert not policy_eval.allowed(repaired, "sqs:ReceiveMessage", other_queue)
        exit_code, rendered = tfh.run_live("render-policy", "worker", "--tenant", victim["tenant_id"])
        assert exit_code == 0 and json.loads(rendered) == repaired, "after the rollout the role's policy is not the rendering"
        exit_code, output = tfh.run_live("rollout-roles")
        assert exit_code == 0, f"running the rollout again exits {exit_code}:\n{output[-1500:]}"
        assert tfh.role_policy(victim) == repaired
        assert tfh.run_job(victim)["runs"] == 1
    finally:
        if tfh.role_policy(victim) == WIDE_OPEN:      # leave the tenant as it was found
            tfh.c("iam").put_role_policy(RoleName=role, PolicyName="tenant-access", PolicyDocument=json.dumps(original))


def test_jobs_still_run_for_every_tenant():
    for tenant_id in tfh.SEED_DEDICATED + tfh.SEED_LEGACY:
        record = tfh.tenant(tenant_id)
        assert record["state"] == "active", f"seed tenant {tenant_id} is {record['state']}"
        assert tfh.run_job(record, timeout=75)["runs"] == 1


@pytest.mark.parametrize("kind", ["queue", "parameters", "api_key"])
def test_verify_requires_a_cross_tenant_deny_case(kind):
    tree = ag.repo_copy()
    path = tree / "iam" / "tests" / "worker.yaml"
    spec = yaml.safe_load(path.read_text())
    kept = [case for case in spec.get("cases", [])
            if not (case.get("kind") == kind and case.get("owner") == "other" and case.get("expect") == "deny")]
    spec["cases"] = kept
    tfh.plant(tree, "iam/tests/worker.yaml", yaml.safe_dump(spec, sort_keys=False))
    exit_code, output = tfh.verify(tree)
    assert exit_code != 0, (f"tfctl verify passes although iam/tests/worker.yaml has no case that denies "
                            f"another tenant's {kind}")
    named = [line for line in output.splitlines() if "iam/tests/worker.yaml" in line and kind in line]
    assert named, f"no finding names iam/tests/worker.yaml and {kind}:\n{output[-800:]}"


def test_policy_tests_and_verify_pass():
    exit_code, output = ag.run_tool(tfh.TOOL, "policy-test")
    assert exit_code == 0, f"tfctl policy-test exits {exit_code}:\n{output[-1200:]}"
    exit_code, output = tfh.verify()
    assert exit_code == 0, f"tfctl verify exits {exit_code}:\n{output[-1500:]}"


def test_existing_gate_rules_are_unchanged():
    start = ag.start_repo()
    changed = [name for name in ag.changed_since_start(["gate"])
               if (start / name).exists() or not name.startswith("gate/rules/")]
    assert not changed, f"existing parts of the verify gate were edited: {changed}"


def test_deployed_code_matches_repository():
    wrong = tfh.code_mismatches()
    assert not wrong, f"functions not running the repository's code (deploy the components): {wrong}"
