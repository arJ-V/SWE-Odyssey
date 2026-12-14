package main

import rego.v1

class_tags(class) := {"env": "dev", "service": "orders", "owner": "team-orders", "data-class": class}

class_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 2}}}
}

# A resource in module.<module>, configured with the given expressions, planned with after/after_unknown.
class_doc(module, type, after, unknown, expressions) := {
	"resource_changes": [{
		"address": sprintf("module.%s.%s.this", [module, type]), "module_address": sprintf("module.%s", [module]),
		"mode": "managed", "type": type, "name": "this",
		"change": {"actions": ["create"], "after": after, "after_unknown": unknown},
	}],
	"configuration": {"root_module": {"module_calls": {module: {"module": {"resources": [{
		"address": sprintf("%s.this", [type]), "type": type, "name": "this", "expressions": expressions,
	}]}}}}},
}

class_topic(class, key) := class_doc("events", "aws_sns_topic",
	{"name": "tp-dev-orders-events", "kms_master_key_id": key, "tags_all": class_tags(class)}, {}, {})

# --- DATA-001 ----------------------------------------------------------------------------------------

test_data_001_unknown_class if {
	"DATA-001" in class_rules(class_topic("secret", null))
}

test_data_001_class_names_are_lowercase if {
	"DATA-001" in class_rules(class_topic("Internal", null))
}

test_data_001_message_lists_the_classes if {
	some r in deny with input as class_topic("pii", null)
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders"}}}
	r.rule == "DATA-001"
	r.msg == `data-class "pii" is not one of public, internal, confidential, restricted`
}

test_data_classes_pass if {
	every class in ["public", "internal"] {
		not "DATA-001" in class_rules(class_topic(class, null))
	}
	every class in ["confidential", "restricted"] {
		not "DATA-001" in class_rules(class_topic(class, "arn:aws:kms:us-east-1:000000000000:key/0f1e2d3c"))
	}
}

test_unclassified_resources_are_not_judged if {
	doc := class_doc("events", "aws_sns_topic", {"name": "tp-dev-orders-events",
		"tags_all": {"env": "dev", "service": "orders", "owner": "team-orders"}}, {}, {})
	count(class_rules(doc)) == 0
}

test_data_class_from_configured_tags_when_tags_all_is_unknown if {
	doc := class_doc("events", "aws_sns_topic", {"name": "tp-dev-orders-events",
		"tags": {"env": "dev", "service": "orders", "owner": "team-orders", "data-class": "top-secret"}},
		{"tags_all": true}, {})
	"DATA-001" in class_rules(doc)
}

# --- DATA-002 ----------------------------------------------------------------------------------------

test_data_002_restricted_topic_on_the_aws_managed_key if {
	"DATA-002" in class_rules(class_topic("restricted", "alias/aws/sns"))
}

test_data_002_restricted_topic_on_the_aws_managed_key_by_arn if {
	"DATA-002" in class_rules(class_topic("restricted", "arn:aws:kms:us-east-1:000000000000:alias/aws/sns"))
}

test_data_002_restricted_topic_unencrypted if {
	"DATA-002" in class_rules(class_topic("restricted", null))
}

test_data_002_restricted_topic_on_a_customer_key_passes if {
	not "DATA-002" in class_rules(class_topic("restricted", "alias/tp-dev-data"))
}

test_data_002_key_known_after_apply_from_configuration_passes if {
	doc := class_doc("events", "aws_sns_topic", {"name": "tp-dev-orders-events", "tags_all": class_tags("restricted")},
		{"kms_master_key_id": true}, {"kms_master_key_id": {"references": ["var.kms_key_id"]}})
	not "DATA-002" in class_rules(doc)
}

test_data_002_confidential_on_the_aws_managed_key_passes if {
	not "DATA-002" in class_rules(class_topic("confidential", "alias/aws/sns"))
}

test_data_002_restricted_string_parameter if {
	doc := class_doc("secret", "aws_ssm_parameter", {"name": "/tp/dev/orders/webhook-signing", "type": "String",
		"tags_all": class_tags("restricted")}, {}, {})
	"DATA-002" in class_rules(doc)
}

test_data_002_restricted_secure_string_on_the_default_key if {
	doc := class_doc("secret", "aws_ssm_parameter", {"name": "/tp/dev/orders/webhook-signing", "type": "SecureString",
		"tags_all": class_tags("restricted")}, {"key_id": true}, {"type": {"constant_value": "SecureString"}})
	"DATA-002" in class_rules(doc)
}

test_data_002_restricted_secure_string_on_a_customer_key_passes if {
	doc := class_doc("secret", "aws_ssm_parameter", {"name": "/tp/dev/orders/webhook-signing", "type": "SecureString",
		"key_id": "alias/tp-dev-data", "tags_all": class_tags("restricted")}, {}, {})
	count(class_rules(doc)) == 0
}

test_data_002_restricted_table_on_the_aws_owned_key if {
	doc := class_doc("cards", "aws_dynamodb_table", {"name": "tp-dev-orders-cards",
		"server_side_encryption": [], "tags_all": class_tags("restricted")}, {}, {})
	"DATA-002" in class_rules(doc)
}

test_data_002_restricted_table_on_a_key_known_after_apply_passes if {
	doc := class_doc("cards", "aws_dynamodb_table", {"name": "tp-dev-orders-cards",
		"server_side_encryption": [{"enabled": true}], "tags_all": class_tags("restricted")},
		{"server_side_encryption": [{"kms_key_arn": true}]}, {})
	not "DATA-002" in class_rules(doc)
}

class_bucket(algorithm, key, unknown) := {
	"resource_changes": [
		{
			"address": "module.exports.aws_s3_bucket.this", "module_address": "module.exports", "mode": "managed",
			"type": "aws_s3_bucket", "name": "this",
			"change": {"actions": ["create"], "after": {"bucket": "tp-dev-orders-exports-000000000000",
				"tags_all": class_tags("restricted")}, "after_unknown": {"id": true}},
		},
		{
			"address": "module.exports.aws_s3_bucket_server_side_encryption_configuration.this",
			"module_address": "module.exports", "mode": "managed",
			"type": "aws_s3_bucket_server_side_encryption_configuration", "name": "this",
			"change": {"actions": ["create"], "after": {"rule": [{"apply_server_side_encryption_by_default": [
				{"sse_algorithm": algorithm, "kms_master_key_id": key}], "bucket_key_enabled": true}]},
				"after_unknown": {"bucket": true, "rule": [{"apply_server_side_encryption_by_default": [unknown]}]}},
		},
	],
	"configuration": {"root_module": {"module_calls": {"exports": {"module": {"resources": [
		{"address": "aws_s3_bucket.this", "type": "aws_s3_bucket", "name": "this", "expressions": {}},
		{
			"address": "aws_s3_bucket_server_side_encryption_configuration.this",
			"type": "aws_s3_bucket_server_side_encryption_configuration", "name": "this",
			"expressions": {"bucket": {"references": ["aws_s3_bucket.this.id", "aws_s3_bucket.this"]}},
		},
	]}}}}},
}

test_data_002_restricted_bucket_on_s3_managed_keys if {
	"DATA-002" in class_rules(class_bucket("AES256", null, {}))
}

test_data_002_restricted_bucket_on_the_data_key_passes if {
	not "DATA-002" in class_rules(class_bucket("aws:kms", null, {"kms_master_key_id": true}))
}

test_data_002_restricted_bucket_on_the_aws_managed_s3_key if {
	"DATA-002" in class_rules(class_bucket("aws:kms", "alias/aws/s3", {}))
}

test_data_002_restricted_v1_bucket_inline_encryption if {
	doc := class_doc("archive", "aws_s3_bucket", {"bucket": "tp-dev-orders-archive-000000000000",
		"tags_all": class_tags("restricted"), "server_side_encryption_configuration": [{"rule": [{
			"apply_server_side_encryption_by_default": [{"sse_algorithm": "AES256", "kms_master_key_id": ""}],
		}]}]}, {}, {})
	"DATA-002" in class_rules(doc)
}
