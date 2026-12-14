# Buckets: every bucket has a public access block that blocks all four settings.
package main

import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_s3_bucket"
	not blocked(rc)
	result := {
		"msg": "no public access block blocking all four settings points at this bucket",
		"rule": "S3-PAB-001",
		"address": rc.address,
	}
}

blocked(bucket) if {
	some pab in plan.bucket_sub_resources(bucket, "aws_s3_bucket_public_access_block")
	values := plan.after(pab)
	values.block_public_acls == true
	values.block_public_policy == true
	values.ignore_public_acls == true
	values.restrict_public_buckets == true
}
