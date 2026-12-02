"""P7: a secret has staged versions; AWSPREVIOUS holds the value before the last change."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

sm = client("secretsmanager")
name = f"probe/p7-{suffix()}"
first = sm.create_secret(Name=name, SecretString="alpha")["VersionId"]
second = sm.put_secret_value(SecretId=name, SecretString="beta")["VersionId"]
current = sm.get_secret_value(SecretId=name)
previous = sm.get_secret_value(SecretId=name, VersionStage="AWSPREVIOUS")
by_id = sm.get_secret_value(SecretId=name, VersionId=first)["SecretString"]
print("AWSCURRENT", current["SecretString"], current["VersionId"] == second, "| AWSPREVIOUS", previous["SecretString"],
      previous["VersionId"] == first, "| by id", by_id)
# moving the stage back restores the old version without creating a new one
sm.update_secret_version_stage(SecretId=name, VersionStage="AWSCURRENT", MoveToVersionId=first, RemoveFromVersionId=second)
after = sm.get_secret_value(SecretId=name)
stages = sm.describe_secret(SecretId=name)["VersionIdsToStages"]
print("after moving AWSCURRENT back:", after["SecretString"], after["VersionId"] == first, stages)
third = sm.put_secret_value(SecretId=name, SecretString="gamma")["VersionId"]
stages3 = sm.describe_secret(SecretId=name)["VersionIdsToStages"]
print("after a third value:", stages3)
try:
    still = sm.get_secret_value(SecretId=name, VersionId=second)["SecretString"]
except ClientError as exc:
    still = f"gone ({exc.response['Error']['Code']})"
print("version without a stage label readable by id:", still)
sm.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
verdict(previous["SecretString"] == "alpha" and after["SecretString"] == "alpha" and after["VersionId"] == first
        and stages.get(second) == ["AWSPREVIOUS"],
        "AWSPREVIOUS is the value before the last change and the stage label can be moved back to a version id")
