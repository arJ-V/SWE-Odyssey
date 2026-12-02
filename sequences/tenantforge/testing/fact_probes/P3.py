"""P3: deleting a secret schedules it; the name stays taken until the window ends unless deletion is
forced, and a scheduled secret can be restored."""
from _probe import *

sm = client("secretsmanager")
name = f"probe/p3/{TAG}"
sm.create_secret(Name=name, SecretString="one")
gone = sm.delete_secret(SecretId=name)
described = sm.describe_secret(SecretId=name)
if not described.get("DeletedDate"):
    fails("P3", f"delete_secret did not schedule: {described}")
notes = [f"delete_secret -> DeletionDate {gone.get('DeletionDate')}"]
try:
    sm.create_secret(Name=name, SecretString="two")
    fails("P3", "create_secret reused the name of a scheduled secret")
except ClientError as exc:
    notes.append(f"create with the scheduled name -> {code(exc)}")
try:
    sm.get_secret_value(SecretId=name)
    fails("P3", "get_secret_value works on a scheduled secret")
except ClientError as exc:
    notes.append(f"get_secret_value -> {code(exc)}")
sm.restore_secret(SecretId=name)
if sm.get_secret_value(SecretId=name)["SecretString"] != "one":
    fails("P3", "restore did not bring the value back")
notes.append("restore_secret brings the value back")
sm.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
try:
    sm.describe_secret(SecretId=name)
    left = True
except ClientError:
    left = False
sm.create_secret(Name=name, SecretString="three")
notes.append(f"force delete -> name free at once (describe after force delete found it: {left})")
sm.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
holds("P3", "; ".join(notes))
