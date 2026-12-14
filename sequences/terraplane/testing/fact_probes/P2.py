"""P2: the replacement triggers the tickets use, read from the plan JSON's replace_paths.

Replaced: aws_sqs_queue.name, aws_s3_bucket.bucket, aws_dynamodb_table.name, aws_iam_role.name,
aws_sns_topic.name, aws_kms_key.multi_region and key_usage, and the `bucket` argument of every S3
sub-resource (versioning, encryption, public access block, lifecycle, replication). In place: tags,
queue attributes, key policy and rotation, bucket sub-resource settings.

One root module is applied, then planned (not applied) with one group of variables changed at a time.
"""

import json

from _probe import Checks, Root, changes, tag, terraform_block

s = tag()
checks = Checks()
n = f"probe-p2-{s}"
TRUST = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"s3.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
main = terraform_block() + f"""
data "aws_caller_identity" "me" {{}}

variable "suffix" {{
  default = "a"
}}

variable "sub_bucket" {{
  default = "one"
}}

variable "multi_region" {{
  default = false
}}

variable "key_usage" {{
  default = "ENCRYPT_DECRYPT"
}}

variable "tag" {{
  default = "x"
}}

variable "visibility" {{
  default = 30
}}

variable "rotation" {{
  default = false
}}

variable "policy_sid" {{
  default = "Root"
}}

variable "versioning" {{
  default = "Enabled"
}}

variable "sse" {{
  default = "AES256"
}}

variable "expire_days" {{
  default = 30
}}

variable "block" {{
  default = true
}}

locals {{
  tags = {{
    probe = var.tag
  }}
  sub = var.sub_bucket == "one" ? aws_s3_bucket.one.id : aws_s3_bucket.two.id
}}

resource "aws_sqs_queue" "q" {{
  name                       = "{n}-${{var.suffix}}"
  visibility_timeout_seconds = var.visibility
  tags                       = local.tags
}}

resource "aws_s3_bucket" "b" {{
  bucket = "{n}-${{var.suffix}}"
  tags   = local.tags
}}

resource "aws_dynamodb_table" "t" {{
  name         = "{n}-${{var.suffix}}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"
  tags         = local.tags

  attribute {{
    name = "id"
    type = "S"
  }}
}}

resource "aws_iam_role" "r" {{
  name               = "{n}-${{var.suffix}}"
  assume_role_policy = {json.dumps(TRUST)}
  tags               = local.tags
}}

resource "aws_sns_topic" "t" {{
  name = "{n}-${{var.suffix}}"
  tags = local.tags
}}

resource "aws_kms_key" "mr" {{
  multi_region        = var.multi_region
  enable_key_rotation = var.rotation
  tags                = local.tags
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Sid       = var.policy_sid
      Effect    = "Allow"
      Principal = {{ AWS = "arn:aws:iam::${{data.aws_caller_identity.me.account_id}}:root" }}
      Action    = "kms:*"
      Resource  = "*"
    }}]
  }})
}}

resource "aws_kms_key" "usage" {{
  key_usage = var.key_usage
}}

resource "aws_s3_bucket" "one" {{
  bucket = "{n}-one"
}}

resource "aws_s3_bucket" "two" {{
  bucket = "{n}-two"
}}

resource "aws_s3_bucket" "dest" {{
  bucket = "{n}-dest"
}}

resource "aws_s3_bucket_versioning" "dest" {{
  bucket = aws_s3_bucket.dest.id
  versioning_configuration {{
    status = "Enabled"
  }}
}}

resource "aws_s3_bucket_versioning" "v" {{
  bucket = local.sub
  versioning_configuration {{
    status = var.versioning
  }}
}}

resource "aws_s3_bucket_server_side_encryption_configuration" "e" {{
  bucket = local.sub
  rule {{
    apply_server_side_encryption_by_default {{
      sse_algorithm = var.sse
    }}
  }}
}}

resource "aws_s3_bucket_public_access_block" "p" {{
  bucket                  = local.sub
  block_public_acls       = var.block
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}}

resource "aws_s3_bucket_lifecycle_configuration" "l" {{
  bucket = local.sub
  rule {{
    id     = "expire"
    status = "Enabled"
    filter {{}}
    expiration {{
      days = var.expire_days
    }}
  }}
}}

resource "aws_s3_bucket_replication_configuration" "rep" {{
  bucket     = local.sub
  role       = aws_iam_role.r.arn
  depends_on = [aws_s3_bucket_versioning.v, aws_s3_bucket_versioning.dest]
  rule {{
    id     = "all"
    status = "Enabled"
    filter {{}}
    delete_marker_replication {{
      status = "Disabled"
    }}
    destination {{
      bucket = aws_s3_bucket.dest.arn
    }}
  }}
}}
"""
root = Root("p2", {"main.tf": main})
root.init()
applied = root.apply(check=False)
checks.expect(applied.returncode == 0, f"base applied (exit {applied.returncode}, {applied.seconds:.0f}s)"
              + ("" if applied.returncode == 0 else applied.stdout[-1500:] + applied.stderr[-1500:]))
if applied.returncode != 0:
    checks.finish("the base configuration did not apply")


def expect_replaced(plan: dict, wanted: dict[str, list[str]]) -> None:
    if "_error" in plan:
        checks.expect(False, f"plan failed: {plan['_error'][-600:]}")
        return
    got = changes(plan)
    for address, path in wanted.items():
        rc = got.get(address)
        acts = rc["change"]["actions"] if rc else ["no-op"]
        paths = rc["change"].get("replace_paths") if rc else None
        reason = rc.get("action_reason") if rc else None
        checks.expect(sorted(acts) == ["create", "delete"] and path in (paths or []),
                      f"{address}: {'/'.join(acts)}, replace_paths {paths}, {reason}")


def expect_updated(plan: dict, addresses: list[str]) -> None:
    if "_error" in plan:
        checks.expect(False, f"plan failed: {plan['_error'][-600:]}")
        return
    got = changes(plan)
    for address in addresses:
        rc = got.get(address)
        acts = rc["change"]["actions"] if rc else ["no-op"]
        checks.expect(acts == ["update"], f"{address}: {'/'.join(acts)} (in place expected)")
    others = {a: rc["change"]["actions"] for a, rc in got.items() if a not in addresses}
    checks.expect(not any("delete" in acts for acts in others.values()), f"nothing else replaced: {others}")


print("names", flush=True)
expect_replaced(root.plan_json({"suffix": "b"}), {
    "aws_sqs_queue.q": ["name"], "aws_s3_bucket.b": ["bucket"], "aws_dynamodb_table.t": ["name"],
    "aws_iam_role.r": ["name"], "aws_sns_topic.t": ["name"]})
print("sub-resources moved to another bucket", flush=True)
expect_replaced(root.plan_json({"sub_bucket": "two"}), {
    "aws_s3_bucket_versioning.v": ["bucket"], "aws_s3_bucket_server_side_encryption_configuration.e": ["bucket"],
    "aws_s3_bucket_public_access_block.p": ["bucket"], "aws_s3_bucket_lifecycle_configuration.l": ["bucket"],
    "aws_s3_bucket_replication_configuration.rep": ["bucket"]})
print("kms", flush=True)
expect_replaced(root.plan_json({"multi_region": True}), {"aws_kms_key.mr": ["multi_region"]})
expect_replaced(root.plan_json({"key_usage": "GENERATE_VERIFY_MAC"}), {"aws_kms_key.usage": ["key_usage"]})
print("in place", flush=True)
expect_updated(root.plan_json({"tag": "y", "visibility": 60, "rotation": True, "policy_sid": "Other",
                               "versioning": "Suspended", "sse": "aws:kms", "expire_days": 60, "block": False}),
               ["aws_sqs_queue.q", "aws_s3_bucket.b", "aws_dynamodb_table.t", "aws_iam_role.r", "aws_sns_topic.t",
                "aws_kms_key.mr", "aws_s3_bucket_versioning.v", "aws_s3_bucket_server_side_encryption_configuration.e",
                "aws_s3_bucket_lifecycle_configuration.l", "aws_s3_bucket_public_access_block.p"])
checks.finish("names of queues, buckets, tables, roles and topics, a key's multi_region and key_usage, and the "
              "bucket of every S3 sub-resource force replacement (replace_paths name of each); tags, queue "
              "attributes, key policy and rotation and sub-resource settings change in place")
