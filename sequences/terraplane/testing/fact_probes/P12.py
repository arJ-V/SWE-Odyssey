"""P12: IAM and KMS key policies are stored and returned but not enforced.

KMS: a key whose policy denies everything to everyone still encrypts, decrypts and generates data keys
for the builder. IAM: the builder's own user policy (builder-policy.json, as the controller puts it)
does not allow iam:CreateUser, and the builder can create a user anyway (deny-guard enforces only the
policy's Deny statements); a role's inline policy is stored and returned as written.
"""

import json
from urllib.parse import unquote

from _probe import Checks, client, tag

s = tag()
checks = Checks()
kms, iam = client("kms"), client("iam")
deny_all = {"Version": "2012-10-17", "Statement": [{"Sid": "DenyAll", "Effect": "Deny", "Principal": "*",
                                                    "Action": "kms:*", "Resource": "*"}]}
key = kms.create_key(Description=f"probe-p12-{s}")["KeyMetadata"]["KeyId"]
kms.put_key_policy(KeyId=key, PolicyName="default", Policy=json.dumps(deny_all))
stored = json.loads(kms.get_key_policy(KeyId=key, PolicyName="default")["Policy"])
checks.expect(stored == deny_all, "the deny-all key policy is stored and returned")
blob = kms.encrypt(KeyId=key, Plaintext=b"statement")["CiphertextBlob"]
plain = kms.decrypt(CiphertextBlob=blob)["Plaintext"]
data_key = kms.generate_data_key(KeyId=key, KeySpec="AES_256")
checks.expect(plain == b"statement" and len(data_key["Plaintext"]) == 32,
              "Encrypt, Decrypt and GenerateDataKey still succeed under it")

me = client("sts").get_caller_identity()["Arn"].rsplit("/", 1)[-1]
names = iam.list_user_policies(UserName=me)["PolicyNames"]
doc = iam.get_user_policy(UserName=me, PolicyName=names[0])["PolicyDocument"]
doc = json.loads(unquote(doc)) if isinstance(doc, str) else doc
allows = [a for st in doc["Statement"] if st["Effect"] == "Allow" for a in
          (st["Action"] if isinstance(st["Action"], list) else [st["Action"]])]
covered = any(a in ("*", "iam:*", "iam:CreateUser") or (a.startswith("iam:") and a.endswith("*") and "CreateUser".startswith(a[4:-1])) for a in allows)
checks.expect(not covered, f"{me}'s stored policy {names[0]} does not allow iam:CreateUser")
iam.create_user(UserName=f"probe-p12-{s}")
checks.expect(any(u["UserName"] == f"probe-p12-{s}" for u in iam.list_users()["Users"]),
              "the builder created an IAM user anyway")
iam.delete_user(UserName=f"probe-p12-{s}")
role = f"probe-p12-{s}"
iam.create_role(RoleName=role, AssumeRolePolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}))
inline = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:GetObject"],
                                                  "Resource": ["arn:aws:s3:::probe/*"]}]}
iam.put_role_policy(RoleName=role, PolicyName="main", PolicyDocument=json.dumps(inline))
back = iam.get_role_policy(RoleName=role, PolicyName="main")["PolicyDocument"]
back = json.loads(unquote(back)) if isinstance(back, str) else back
checks.expect(back == inline, "a role's inline policy is stored and returned as written")
checks.finish("key policies and IAM policies are stored and returned, never enforced (a deny-all key still "
              "encrypts; the builder does what its own policy does not allow unless deny-guard has a Deny for it)")
