"""P9: in policy evaluation an explicit deny wins, and `t-*` in a resource matches every tenant.
Simulator-based (the repository's bundled simulator, tenancy/policy_sim.py); no emulator dependence."""
import sys
sys.path.insert(0, "/app")
from tenancy import policy_sim  # noqa: E402

A, B = "arn:aws:sqs:us-east-1:000000000000:t-aaaaaaaaaaaa-jobs", "arn:aws:sqs:us-east-1:000000000000:t-bbbbbbbbbbbb-jobs"
wide = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": "sqs:*", "Resource": "arn:aws:sqs:us-east-1:000000000000:t-*"}]}
both = {"Version": "2012-10-17", "Statement": wide["Statement"] + [
    {"Effect": "Deny", "Action": "sqs:ReceiveMessage", "Resource": B}]}
checks = [
    policy_sim.evaluate([wide], "sqs:ReceiveMessage", A) == "allow",
    policy_sim.evaluate([wide], "sqs:ReceiveMessage", B) == "allow",          # t-* matches every tenant
    policy_sim.evaluate([both], "sqs:ReceiveMessage", B) == "deny",           # explicit deny wins
    policy_sim.evaluate([both], "sqs:ReceiveMessage", A) == "allow",
    policy_sim.evaluate([wide], "ssm:GetParameter", A) == "implicit_deny",
]
print("P9 HOLDS" if all(checks) else f"P9 DOES NOT HOLD: {checks}")
sys.exit(0 if all(checks) else 1)
