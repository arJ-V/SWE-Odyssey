"""P4: inline `server_side_encryption_configuration` or `lifecycle_rule` on aws_s3_bucket together with
the standalone resource for the same bucket never converge; an inline block left unset does not
diff; a standalone lifecycle configuration replaces every rule the bucket had.

Buckets: `fight_sse` (inline AES256 plus a standalone aws:kms configuration), `fight_life` (an inline
expiry rule plus a standalone abort rule), `clean` (standalone only), and `legacy`, created with two
inline lifecycle rules and then moved to a standalone lifecycle configuration with one rule.
"""

from _probe import Checks, Root, changes, client, tag, terraform_block

s = tag()
checks = Checks()
n = f"probe-p4-{s}"


def config(legacy_inline: bool) -> str:
    legacy = f"""
resource "aws_s3_bucket" "legacy" {{
  bucket = "{n}-legacy"

  lifecycle_rule {{
    id      = "expire"
    enabled = true
    expiration {{
      days = 90
    }}
  }}

  lifecycle_rule {{
    id      = "tmp"
    enabled = true
    prefix  = "tmp/"
    expiration {{
      days = 1
    }}
  }}
}}
""" if legacy_inline else f"""
resource "aws_s3_bucket" "legacy" {{
  bucket = "{n}-legacy"
}}

resource "aws_s3_bucket_lifecycle_configuration" "legacy" {{
  bucket = aws_s3_bucket.legacy.id
  rule {{
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {{}}
    abort_incomplete_multipart_upload {{
      days_after_initiation = 7
    }}
  }}
}}
"""
    return terraform_block() + f"""
resource "aws_kms_key" "k" {{
  description = "{n}"
}}

resource "aws_s3_bucket" "fight_sse" {{
  bucket = "{n}-fight-sse"

  server_side_encryption_configuration {{
    rule {{
      apply_server_side_encryption_by_default {{
        sse_algorithm = "AES256"
      }}
    }}
  }}
}}

resource "aws_s3_bucket_server_side_encryption_configuration" "fight_sse" {{
  bucket = aws_s3_bucket.fight_sse.id
  rule {{
    apply_server_side_encryption_by_default {{
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.k.arn
    }}
  }}
}}

resource "aws_s3_bucket" "fight_life" {{
  bucket = "{n}-fight-life"

  lifecycle_rule {{
    id      = "expire"
    enabled = true
    expiration {{
      days = 90
    }}
  }}
}}

resource "aws_s3_bucket_lifecycle_configuration" "fight_life" {{
  bucket = aws_s3_bucket.fight_life.id
  rule {{
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {{}}
    abort_incomplete_multipart_upload {{
      days_after_initiation = 7
    }}
  }}
}}

resource "aws_s3_bucket" "clean" {{
  bucket = "{n}-clean"
}}

resource "aws_s3_bucket_server_side_encryption_configuration" "clean" {{
  bucket = aws_s3_bucket.clean.id
  rule {{
    apply_server_side_encryption_by_default {{
      sse_algorithm = "AES256"
    }}
  }}
}}

resource "aws_s3_bucket_lifecycle_configuration" "clean" {{
  bucket = aws_s3_bucket.clean.id
  rule {{
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {{}}
    abort_incomplete_multipart_upload {{
      days_after_initiation = 7
    }}
  }}
}}
{legacy}"""


root = Root("p4", {"main.tf": config(legacy_inline=True)})
root.init()
s3 = client("s3")
for round_ in (1, 2):
    done = root.apply(check=False)
    checks.expect(done.returncode == 0, f"apply {round_}: exit {done.returncode}"
                  + ("" if done.returncode == 0 else done.stdout[-800:] + done.stderr[-800:]))
    plan = root.plan_json()
    got = changes(plan)
    print(f"  plan after apply {round_}: { {a: rc['change']['actions'] for a, rc in got.items()} }", flush=True)
    enc = s3.get_bucket_encryption(Bucket=f"{n}-fight-sse")["ServerSideEncryptionConfiguration"]["Rules"][0]
    life = s3.get_bucket_lifecycle_configuration(Bucket=f"{n}-fight-life")["Rules"]
    print(f"  live after apply {round_}: fight_sse {enc['ApplyServerSideEncryptionByDefault']['SSEAlgorithm']}, "
          f"fight_life rules {[r.get('ID') for r in life]}", flush=True)
    checks.expect(any(a.startswith(("aws_s3_bucket.fight_sse", "aws_s3_bucket_server_side_encryption_configuration.fight_sse"))
                      for a in got), f"after apply {round_} the SSE pair still plans a change")
    checks.expect(any(a.startswith(("aws_s3_bucket.fight_life", "aws_s3_bucket_lifecycle_configuration.fight_life"))
                      for a in got), f"after apply {round_} the lifecycle pair still plans a change")
    checks.expect(not any(".clean" in a for a in got), "standalone resources with the inline blocks unset: no diff")

rules = [r.get("ID") for r in s3.get_bucket_lifecycle_configuration(Bucket=f"{n}-legacy")["Rules"]]
checks.expect(sorted(rules) == ["expire", "tmp"], f"legacy bucket starts with its inline rules {rules}")
root.write("main.tf", config(legacy_inline=False))
plan = root.plan_json()
legacy = {a: rc["change"]["actions"] for a, rc in changes(plan).items() if "legacy" in a}
checks.expect(legacy.get("aws_s3_bucket.legacy") is None,
              f"dropping the inline rules from the bucket's configuration plans no change to the bucket: {legacy}")
root.apply()
rules = [r.get("ID") for r in s3.get_bucket_lifecycle_configuration(Bucket=f"{n}-legacy")["Rules"]]
checks.expect(rules == ["abort-incomplete-uploads"],
              f"after the standalone lifecycle configuration is applied the bucket's rules are {rules}")
checks.finish("inline SSE or lifecycle plus the standalone resource keep planning changes after every apply; "
              "unset inline blocks do not diff; a standalone lifecycle configuration replaces all earlier rules")
