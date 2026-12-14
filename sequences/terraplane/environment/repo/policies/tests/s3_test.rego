package main

import rego.v1

s3_tags := {"env": "dev", "service": "reports", "owner": "team-analytics"}

s3_config(with_pab) := {"root_module": {"module_calls": {"output": {"module": {"resources": array.concat(
	[{"address": "aws_s3_bucket.this", "type": "aws_s3_bucket", "name": "this", "expressions": {}}],
	[r | with_pab; r := {
		"address": "aws_s3_bucket_public_access_block.this",
		"type": "aws_s3_bucket_public_access_block",
		"name": "this",
		"expressions": {"bucket": {"references": ["aws_s3_bucket.this.id", "aws_s3_bucket.this"]}},
	}],
)}}}}}

s3_bucket := {
	"address": "module.output.aws_s3_bucket.this", "module_address": "module.output", "mode": "managed",
	"type": "aws_s3_bucket", "name": "this",
	"change": {"actions": ["create"], "after": {"bucket": "tp-dev-reports-output-000000000000", "tags_all": s3_tags},
		"after_unknown": {}},
}

s3_pab(blocked) := {
	"address": "module.output.aws_s3_bucket_public_access_block.this", "module_address": "module.output",
	"mode": "managed", "type": "aws_s3_bucket_public_access_block", "name": "this",
	"change": {"actions": ["create"], "after": {"block_public_acls": true, "block_public_policy": blocked,
		"ignore_public_acls": true, "restrict_public_buckets": true}, "after_unknown": {"bucket": true}},
}

s3_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "reports"}
		with data.catalog as {"services": {"reports": {"owner": "team-analytics"}}}
}

test_s3_pab_001_no_public_access_block if {
	"S3-PAB-001" in s3_rules({"resource_changes": [s3_bucket], "configuration": s3_config(false)})
}

test_s3_pab_001_partly_blocked if {
	"S3-PAB-001" in s3_rules({"resource_changes": [s3_bucket, s3_pab(false)], "configuration": s3_config(true)})
}

test_s3_blocked_bucket_passes if {
	not "S3-PAB-001" in s3_rules({"resource_changes": [s3_bucket, s3_pab(true)], "configuration": s3_config(true)})
}
