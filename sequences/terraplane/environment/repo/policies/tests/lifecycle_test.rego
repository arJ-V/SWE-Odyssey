package main

import rego.v1

lifecycle_tags := {"env": "dev", "service": "orders", "owner": "team-orders"}

lifecycle_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 1}}}
}

lifecycle_bucket_change := {
	"address": "module.exports.aws_s3_bucket.this", "module_address": "module.exports", "mode": "managed",
	"type": "aws_s3_bucket", "name": "this",
	"change": {"actions": ["create"], "after": {"bucket": "tp-dev-orders-exports-000000000000",
		"lifecycle_rule": [], "tags_all": lifecycle_tags}, "after_unknown": {"id": true, "lifecycle_rule": []}},
}

lifecycle_configuration_change(rules) := {
	"address": "module.exports.aws_s3_bucket_lifecycle_configuration.this", "module_address": "module.exports",
	"mode": "managed", "type": "aws_s3_bucket_lifecycle_configuration", "name": "this",
	"change": {"actions": ["create"], "after": {"rule": rules}, "after_unknown": {"bucket": true, "id": true}},
}

# How OpenTofu plans `filter {}` with provider 5.x.
lifecycle_empty_filter := [{"and": [], "object_size_greater_than": null, "object_size_less_than": null,
	"prefix": "", "tag": []}]

lifecycle_abort_rule := {
	"id": "abort-incomplete-uploads", "status": "Enabled", "prefix": "", "filter": lifecycle_empty_filter,
	"abort_incomplete_multipart_upload": [{"days_after_initiation": 7}], "expiration": [],
	"noncurrent_version_expiration": [], "noncurrent_version_transition": [], "transition": [],
}

lifecycle_expire_rule := {
	"id": "expire", "status": "Enabled", "prefix": "", "filter": lifecycle_empty_filter,
	"abort_incomplete_multipart_upload": [], "expiration": [{"days": 30, "date": null, "expired_object_delete_marker": false}],
	"noncurrent_version_expiration": [], "noncurrent_version_transition": [], "transition": [],
}

lifecycle_config(with_configuration) := {"root_module": {"module_calls": {"exports": {"module": {"resources": array.concat(
	[{"address": "aws_s3_bucket.this", "type": "aws_s3_bucket", "name": "this", "expressions": {}}],
	[r | with_configuration; r := {
		"address": "aws_s3_bucket_lifecycle_configuration.this",
		"type": "aws_s3_bucket_lifecycle_configuration",
		"name": "this",
		"expressions": {"bucket": {"references": ["aws_s3_bucket.this.id", "aws_s3_bucket.this"]}},
	}],
)}}}}}

lifecycle_doc(rules) := {
	"resource_changes": [lifecycle_bucket_change, lifecycle_configuration_change(rules)],
	"configuration": lifecycle_config(true),
}

# --- S3-LIFE-001 -------------------------------------------------------------------------------------

test_s3_life_001_no_lifecycle if {
	"S3-LIFE-001" in lifecycle_rules({"resource_changes": [lifecycle_bucket_change], "configuration": lifecycle_config(false)})
}

test_s3_life_001_configuration_of_another_bucket_does_not_count if {
	doc := {
		"resource_changes": [lifecycle_bucket_change, lifecycle_configuration_change([lifecycle_abort_rule])],
		"configuration": {"root_module": {"module_calls": {"exports": {"module": {"resources": [
			{"address": "aws_s3_bucket.this", "type": "aws_s3_bucket", "name": "this", "expressions": {}},
			{"address": "aws_s3_bucket_lifecycle_configuration.this", "type": "aws_s3_bucket_lifecycle_configuration",
				"name": "this", "expressions": {"bucket": {"references": ["var.other_bucket"]}}},
		]}}}}},
	}
	"S3-LIFE-001" in lifecycle_rules(doc)
}

test_s3_life_001_only_disabled_rules if {
	"S3-LIFE-001" in lifecycle_rules(lifecycle_doc([object.union(lifecycle_abort_rule, {"status": "Disabled"})]))
}

test_s3_life_001_v1_inline_expiry_passes if {
	bucket := object.union(lifecycle_bucket_change, {"change": {"actions": ["create"], "after_unknown": {"id": true},
		"after": {"bucket": "tp-dev-orders-exports-000000000000", "tags_all": lifecycle_tags,
			"lifecycle_rule": [{"id": "expire", "enabled": true, "prefix": "", "expiration": [{"days": 7}]}]}}})
	not "S3-LIFE-001" in lifecycle_rules({"resource_changes": [bucket], "configuration": lifecycle_config(false)})
}

test_s3_life_001_v1_without_expiry if {
	bucket := object.union(lifecycle_bucket_change, {"change": {"actions": ["update"], "after_unknown": {},
		"after": {"bucket": "tp-dev-orders-exports-000000000000", "tags_all": lifecycle_tags, "lifecycle_rule": []}}})
	"S3-LIFE-001" in lifecycle_rules({"resource_changes": [bucket], "configuration": lifecycle_config(false)})
}

test_s3_life_001_unchanged_configuration_counts if {
	unchanged := object.union(lifecycle_configuration_change([lifecycle_abort_rule]),
		{"change": {"actions": ["no-op"], "after": {"rule": [lifecycle_abort_rule]}, "after_unknown": {}}})
	doc := {"resource_changes": [lifecycle_bucket_change, unchanged], "configuration": lifecycle_config(true)}
	not "S3-LIFE-001" in lifecycle_rules(doc)
}

# --- S3-LIFE-002 -------------------------------------------------------------------------------------

test_s3_life_002_expiry_only if {
	"S3-LIFE-002" in lifecycle_rules(lifecycle_doc([lifecycle_expire_rule]))
}

test_s3_life_002_abort_limited_to_a_prefix if {
	rule := object.union(lifecycle_abort_rule, {"filter": [object.union(lifecycle_empty_filter[0], {"prefix": "uploads/"})]})
	"S3-LIFE-002" in lifecycle_rules(lifecycle_doc([rule]))
}

test_s3_life_002_abort_limited_to_tagged_objects if {
	rule := object.union(lifecycle_abort_rule, {"filter": [object.union(lifecycle_empty_filter[0],
		{"tag": [{"key": "kind", "value": "upload"}]})]})
	"S3-LIFE-002" in lifecycle_rules(lifecycle_doc([rule]))
}

test_s3_life_002_abort_rule_disabled if {
	rules := [object.union(lifecycle_abort_rule, {"status": "Disabled"}), lifecycle_expire_rule]
	found := lifecycle_rules(lifecycle_doc(rules))
	"S3-LIFE-002" in found
	not "S3-LIFE-001" in found
}

test_s3_life_bucket_v2_shape_passes if {
	found := lifecycle_rules(lifecycle_doc([lifecycle_abort_rule, lifecycle_expire_rule]))
	not "S3-LIFE-001" in found
	not "S3-LIFE-002" in found
}

test_s3_life_rule_without_filter_passes if {
	rule := object.remove(lifecycle_abort_rule, ["filter"])
	not "S3-LIFE-002" in lifecycle_rules(lifecycle_doc([rule]))
}

test_s3_life_rules_known_after_apply_pass if {
	configuration := object.union(lifecycle_configuration_change([]),
		{"change": {"actions": ["create"], "after": {}, "after_unknown": {"bucket": true, "rule": true}}})
	found := lifecycle_rules({"resource_changes": [lifecycle_bucket_change, configuration], "configuration": lifecycle_config(true)})
	not "S3-LIFE-001" in found
	not "S3-LIFE-002" in found
}
