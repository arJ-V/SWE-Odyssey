"""Provisioning: Lambda tf-provisioner and the lifecycle state machines listed in the resource manifest."""

import json

import yaml

import support

ORDER = 40


def deploy():
    role = support.ensure_role("tf-provisioner-role", support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                               inline={"access": support.role_policy("tf-provisioner-role")})
    support.ensure_function(
        "tf-provisioner", role_arn=role, runtime="python3.11", handler="handler.lambda_handler",
        code=support.package_service(support.REPO / "services" / "provisioner"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, "TF_ACCOUNT_ID": support.account_id()},
        timeout=90, memory=256)
    machine_role = support.ensure_role("tf-machine-role", support.service_trust("states.amazonaws.com"),
                                       inline={"access": support.role_policy("tf-machine-role")})
    manifest = yaml.safe_load((support.REPO / "tenancy" / "resources.yaml").read_text())
    for machine in manifest.get("machines", []):
        text = (support.REPO / machine["definition"]).read_text()
        text = text.replace("${tf-provisioner}", support.function_arn("tf-provisioner"))
        support.ensure_state_machine(machine["name"], json.loads(text), machine_role)
