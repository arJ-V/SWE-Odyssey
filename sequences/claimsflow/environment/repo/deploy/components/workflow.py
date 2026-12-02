"""The claim workflow: cf-validate, cf-fraud, cf-route, cf-notify and the state machine ClaimMachine."""

import sys

import support

ORDER = 20

FUNCTIONS = {"cf-validate": "validate", "cf-fraud": "fraud", "cf-route": "route", "cf-notify": "notify"}


def definition() -> dict:
    """The hand-written states of workflow/claim_machine.asl.json plus the routing states built
    from rules/ (the routing states in the file are not what gets deployed)."""
    if str(support.REPO) not in sys.path:
        sys.path.insert(0, str(support.REPO))
    from workflow import generator
    return generator.compose(support.REPO)


def deploy() -> None:
    support.ensure_topic("cf-notifications")
    arns = support.service_functions(FUNCTIONS, timeout=30)
    role_arn = support.ensure_role(
        "cf-machine-role", support.service_trust("states.amazonaws.com"),
        inline={"invoke": {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": sorted(arns.values())}]}})
    support.ensure_state_machine("ClaimMachine", definition(), role_arn)
    support.log("workflow ready")
