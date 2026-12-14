"""Settlement: SettlementMachine, its two step functions and the nightly start (docs/adr/0012-settlement.md)."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role, ensure_rule,
                     ensure_state_machine, log, package_service, role_policy, service_trust)

ORDER = 75

MACHINE = "SettlementMachine"
COMPUTE, POST, START = "ll-settlement-compute", "ll-settlement-post", "ll-settlement-start"
SCHEDULE_RULE = "ll-settlement-nightly"


def _function(name: str, directory: str, environment: dict | None = None) -> str:
    role_arn = ensure_role(f"{name}-role", LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(f"{name}-role"))
    return ensure_function(
        name,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / directory),
        environment=dict({"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, **(environment or {})),
        timeout=60,
        memory=256,
    )


def definition(compute_arn: str, post_arn: str) -> dict:
    """ComputeNet -> PostSettlement. A step that fails ends the execution in the Fail state named after it."""
    busy = [{"ErrorEquals": ["Lambda.ServiceException", "Lambda.TooManyRequestsException", "States.Timeout"],
             "IntervalSeconds": 2, "MaxAttempts": 2, "BackoffRate": 2.0}]
    return {
        "Comment": "Settle one merchant through one day",
        "StartAt": "ComputeNet",
        "States": {
            "ComputeNet": {
                "Type": "Task", "Resource": compute_arn, "ResultPath": "$.settlement", "Retry": busy,
                "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.failure", "Next": "ComputeNetFailed"}],
                "Next": "PostSettlement"},
            "PostSettlement": {
                "Type": "Task", "Resource": post_arn, "InputPath": "$.settlement", "ResultPath": "$.posted", "Retry": busy,
                "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.failure", "Next": "PostSettlementFailed"}],
                "Next": "Settled"},
            "ComputeNetFailed": {"Type": "Fail", "Error": "ComputeNetFailed",
                                 "Cause": "the net could not be computed; nothing was posted"},
            "PostSettlementFailed": {"Type": "Fail", "Error": "PostSettlementFailed",
                                     "Cause": "the settlement could not be posted; nothing was written"},
            "Settled": {"Type": "Succeed"},
        },
    }


def deploy() -> None:
    compute_arn = _function(COMPUTE, "settlement_compute")
    post_arn = _function(POST, "settlement_post")
    machine_role = ensure_role("ll-settlement-machine-role", service_trust("states.amazonaws.com"),
                               inline=role_policy("ll-settlement-machine-role"))
    machine_arn = ensure_state_machine(MACHINE, definition(compute_arn, post_arn), machine_role)
    start_arn = _function(START, "settlement_start", {"STATE_MACHINE_ARN": machine_arn})
    ensure_rule(SCHEDULE_RULE, schedule="cron(15 0 * * ? *)", targets=[{"Id": "settlement-start", "Arn": start_arn}])
    log(f"settlement ready: {MACHINE} ({COMPUTE} -> {POST}), started nightly by {SCHEDULE_RULE}")
