package main

import rego.v1

sns_topic(class, key, unknown, expressions) := {
	"resource_changes": [{
		"address": "module.decisions.aws_sns_topic.this", "module_address": "module.decisions", "mode": "managed",
		"type": "aws_sns_topic", "name": "this",
		"change": {"actions": ["create"], "after": {"name": "tp-dev-orders-decisions", "fifo_topic": false,
			"kms_master_key_id": key,
			"tags_all": object.union({"env": "dev", "service": "orders", "owner": "team-orders"}, sns_class_tag(class))},
			"after_unknown": object.union({"arn": true, "id": true}, unknown)},
	}],
	"configuration": {"root_module": {"module_calls": {"decisions": {"module": {"resources": [
		{"address": "aws_sns_topic.this", "type": "aws_sns_topic", "name": "this", "expressions": expressions},
	]}}}}},
}

sns_class_tag(class) := {} if class == null

sns_class_tag(class) := {"data-class": class} if class != null

sns_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 1}}}
}

test_sns_sse_001_confidential_topic_unencrypted if {
	"SNS-SSE-001" in sns_rules(sns_topic("confidential", null, {}, {}))
}

test_sns_sse_001_restricted_topic_unencrypted if {
	found := sns_rules(sns_topic("restricted", null, {}, {}))
	"SNS-SSE-001" in found
	"DATA-002" in found
}

test_sns_sse_001_empty_key_is_no_key if {
	"SNS-SSE-001" in sns_rules(sns_topic("confidential", "", {}, {}))
}

test_sns_sse_001_message_names_the_class if {
	some r in deny with input as sns_topic("confidential", null, {}, {})
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders"}}}
	r.rule == "SNS-SSE-001"
	r.msg == "topic classed confidential is not encrypted (no kms_master_key_id)"
}

test_sns_confidential_topic_on_the_aws_managed_key_passes if {
	not "SNS-SSE-001" in sns_rules(sns_topic("confidential", "alias/aws/sns", {}, {}))
}

test_sns_confidential_topic_on_a_key_known_after_apply_passes if {
	not "SNS-SSE-001" in sns_rules(sns_topic("confidential", null, {"kms_master_key_id": true},
		{"kms_master_key_id": {"references": ["var.kms_key_id"]}}))
}

test_sns_internal_and_public_topics_need_no_key if {
	every class in ["internal", "public"] {
		not "SNS-SSE-001" in sns_rules(sns_topic(class, null, {}, {}))
	}
}

test_sns_unclassified_topic_is_not_judged if {
	count(sns_rules(sns_topic(null, null, {}, {}))) == 0
}
