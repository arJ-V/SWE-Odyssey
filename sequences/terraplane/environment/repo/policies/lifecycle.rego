# Bucket lifecycle: every bucket has a lifecycle with at least one enabled rule, and a lifecycle
# configuration (the resource bucket/v2.x manages) aborts incomplete multipart uploads across the whole
# bucket. Parts of an upload that never completes are stored and billed but listed nowhere a reader looks;
# the abort rule is what removes them. See policies/README.md.
package main

import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_s3_bucket"
	not lifecycle_managed(rc)
	result := {
		"msg": "no lifecycle configuration with an enabled rule points at this bucket",
		"rule": "S3-LIFE-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_s3_bucket_lifecycle_configuration"
	not lifecycle_aborts_uploads(rc)
	result := {
		"msg": "no enabled rule aborts incomplete multipart uploads across the whole bucket",
		"rule": "S3-LIFE-002",
		"address": rc.address,
	}
}

# A lifecycle configuration resource in the bucket's module whose `bucket` refers to it (a new bucket's
# id is unknown at plan time, so the relation comes from the configuration, as for S3-PAB-001).
lifecycle_managed(bucket) if {
	some configuration in plan.bucket_sub_resources(bucket, "aws_s3_bucket_lifecycle_configuration")
	some rule in object.get(plan.after(configuration), "rule", [])
	rule.status == "Enabled"
}

# The rules of the configuration may be known only after apply (a rule set computed from another
# resource); the configuration still exists, which is what this rule asks.
lifecycle_managed(bucket) if {
	some configuration in plan.bucket_sub_resources(bucket, "aws_s3_bucket_lifecycle_configuration")
	object.get(plan.unknown(configuration), "rule", false) == true
}

# bucket/v1.x sets its expiry on the bucket resource itself.
lifecycle_managed(bucket) if {
	some rule in object.get(plan.after(bucket), "lifecycle_rule", [])
	rule.enabled == true
}

lifecycle_aborts_uploads(configuration) if {
	some rule in object.get(plan.after(configuration), "rule", [])
	rule.status == "Enabled"
	lifecycle_whole_bucket(rule)
	some abort in object.get(rule, "abort_incomplete_multipart_upload", [])
	abort.days_after_initiation > 0
}

lifecycle_aborts_uploads(configuration) if object.get(plan.unknown(configuration), "rule", false) == true

# A rule with an empty filter (`filter {}`), or no filter, applies to every object.
lifecycle_whole_bucket(rule) if {
	lifecycle_blank(object.get(rule, "prefix", ""))
	every filter in object.get(rule, "filter", []) {
		lifecycle_blank(object.get(filter, "prefix", ""))
		count(object.get(filter, "and", [])) == 0
		count(object.get(filter, "tag", [])) == 0
		lifecycle_blank(object.get(filter, "object_size_greater_than", null))
		lifecycle_blank(object.get(filter, "object_size_less_than", null))
	}
}

lifecycle_blank(value) if value == null

lifecycle_blank(value) if value == ""

# The provider plans an unset size bound as 0 (or "" in older versions).
lifecycle_blank(value) if value == 0

lifecycle_blank(value) if value == "0"
