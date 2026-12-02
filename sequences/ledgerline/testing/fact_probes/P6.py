"""P6: KMS Decrypt fails unless the encryption context equals the one used to encrypt."""

import base64

from botocore.exceptions import ClientError

from _probe import client, result, tag

kms = client("kms")
key = kms.create_key(Description=f"probe-p6-{tag()}")["KeyMetadata"]["KeyId"]
blob = kms.encrypt(KeyId=key, Plaintext=b"card_1234", EncryptionContext={"account_id": "acct-a"})["CiphertextBlob"]


def attempt(context):
    try:
        args = {"EncryptionContext": context} if context is not None else {}
        return kms.decrypt(CiphertextBlob=blob, KeyId=key, **args)["Plaintext"].decode()
    except ClientError as exc:
        return f"ERROR {exc.response['Error']['Code']}"


right, wrong, none = attempt({"account_id": "acct-a"}), attempt({"account_id": "acct-b"}), attempt(None)
data_key = kms.generate_data_key(KeyId=key, KeySpec="AES_256", EncryptionContext={"account_id": "acct-a"})
result(right == "card_1234" and wrong.startswith("ERROR") and none.startswith("ERROR") and len(data_key["Plaintext"]) == 32,
       f"right context -> {right!r}; another account's context -> {wrong}; no context -> {none}; "
       f"ciphertext is {len(base64.b64encode(blob))} base64 characters; GenerateDataKey with a context works")
