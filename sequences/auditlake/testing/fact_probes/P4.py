"""P4: KMS Decrypt needs the same encryption context that was used to encrypt."""
from botocore.exceptions import ClientError

from _probe import client, done, suffix

kms = client("kms")
key = kms.create_key(Description=f"probe-p4-{suffix()}")["KeyMetadata"]["KeyId"]
dk = kms.generate_data_key(KeyId=key, KeySpec="AES_256", EncryptionContext={"tenant": "t-a"})
same = kms.decrypt(CiphertextBlob=dk["CiphertextBlob"], EncryptionContext={"tenant": "t-a"})["Plaintext"] == dk["Plaintext"]
results = {}
for name, context in (("other", {"tenant": "t-b"}), ("none", None)):
    try:
        args = {"CiphertextBlob": dk["CiphertextBlob"]}
        if context:
            args["EncryptionContext"] = context
        kms.decrypt(**args)
        results[name] = "decrypted"
    except ClientError as exc:
        results[name] = exc.response["Error"]["Code"]
print("same context:", same, "| wrong/missing context:", results)
done(same and all(v != "decrypted" for v in results.values()),
     f"decrypt with another or no context fails ({results})")
