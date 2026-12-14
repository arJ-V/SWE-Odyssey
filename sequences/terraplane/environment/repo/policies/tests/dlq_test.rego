package main

import rego.v1

dlq_tags := {"env": "prod", "service": "orders", "owner": "team-orders"}

dlq_rules(doc, tier) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "prod", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": tier}}}
}

dlq_queue_change(name, after, unknown) := {
	"address": sprintf("module.jobs.aws_sqs_queue.%s", [name]), "module_address": "module.jobs", "mode": "managed",
	"type": "aws_sqs_queue", "name": name,
	"change": {"actions": ["create"], "after": object.union({"sqs_managed_sse_enabled": true, "tags_all": dlq_tags}, after),
		"after_unknown": unknown},
}

# queue/v2.1's shape: aws_sqs_queue.this redrives to aws_sqs_queue.dlq[0] when dlq is not null.
dlq_module_config(redrives) := {"root_module": {"module_calls": {"jobs": {"module": {"resources": [
	{"address": "aws_sqs_queue.dlq", "type": "aws_sqs_queue", "name": "dlq", "expressions": {}},
	{"address": "aws_sqs_queue.this", "type": "aws_sqs_queue", "name": "this", "expressions": {
		"redrive_policy": {"references": [r | redrives; some r in ["aws_sqs_queue.dlq[0].arn", "aws_sqs_queue.dlq[0]", "aws_sqs_queue.dlq", "var.dlq.max_receive_count", "var.dlq"]]},
	}},
]}}}}}

dlq_new_pair := {
	"resource_changes": [
		dlq_queue_change("dlq", {"name": "tp-prod-orders-jobs-dlq"}, {"arn": true}),
		dlq_queue_change("this", {"name": "tp-prod-orders-jobs"}, {"arn": true, "redrive_policy": true}),
	],
	"configuration": dlq_module_config(true),
}

dlq_queue_alone := {
	"resource_changes": [dlq_queue_change("this", {"name": "tp-prod-orders-jobs", "redrive_policy": null}, {"arn": true})],
	"configuration": dlq_module_config(false),
}

test_sqs_dlq_001_tier_1_queue_without_dlq if {
	"SQS-DLQ-001" in dlq_rules(dlq_queue_alone, 1)
}

test_sqs_dlq_001_tier_0_queue_without_dlq if {
	"SQS-DLQ-001" in dlq_rules(dlq_queue_alone, 0)
}

test_sqs_dlq_001_message_names_the_tier if {
	some r in deny with input as dlq_queue_alone
		with data.stack as {"env": "prod", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 1}}}
	r.rule == "SQS-DLQ-001"
	r.address == "module.jobs.aws_sqs_queue.this"
	r.msg == "queue of a tier 1 service has no dead-letter queue (no redrive_policy)"
}

test_sqs_dlq_tier_2_queue_without_dlq_passes if {
	not "SQS-DLQ-001" in dlq_rules(dlq_queue_alone, 2)
}

test_sqs_dlq_unranked_service_is_not_judged if {
	found := {r.rule | some r in deny} with input as dlq_queue_alone
		with data.stack as {"env": "prod", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders"}}}
	not "SQS-DLQ-001" in found
}

test_sqs_dlq_new_queue_and_its_dlq_pass if {
	not "SQS-DLQ-001" in dlq_rules(dlq_new_pair, 1)
}

test_sqs_dlq_existing_dlq_named_by_arn_passes if {
	arn := "arn:aws:sqs:us-east-1:000000000000:tp-prod-orders-jobs-dlq"
	doc := {
		"resource_changes": [
			object.union(dlq_queue_change("dlq", {"name": "tp-prod-orders-jobs-dlq", "arn": arn}, {}),
				{"change": {"actions": ["update"]}}),
			object.union(dlq_queue_change("this", {"name": "tp-prod-orders-jobs", "arn": "arn:aws:sqs:us-east-1:000000000000:tp-prod-orders-jobs",
				"redrive_policy": json.marshal({"deadLetterTargetArn": arn, "maxReceiveCount": 5})}, {}),
				{"change": {"actions": ["no-op"]}}),
		],
		"configuration": {"root_module": {"module_calls": {"jobs": {"module": {"resources": []}}}}},
	}
	not "SQS-DLQ-001" in dlq_rules(doc, 1)
}

test_sqs_dlq_redrive_allow_policy_marks_a_dlq if {
	doc := {
		"resource_changes": [dlq_queue_change("parking", {"name": "tp-prod-orders-parking",
			"redrive_allow_policy": json.marshal({"redrivePermission": "byQueue", "sourceQueueArns": ["arn:aws:sqs:us-east-1:000000000000:tp-prod-orders-jobs"]})},
			{"arn": true})],
		"configuration": {"root_module": {"module_calls": {"jobs": {"module": {"resources": []}}}}},
	}
	not "SQS-DLQ-001" in dlq_rules(doc, 1)
}

test_sqs_dlq_001_redrive_removed_in_place if {
	doc := {
		"resource_changes": [object.union(dlq_queue_change("this", {"name": "tp-prod-orders-jobs", "redrive_policy": ""}, {}),
			{"change": {"actions": ["update"]}})],
		"configuration": dlq_module_config(false),
	}
	"SQS-DLQ-001" in dlq_rules(doc, 1)
}

test_sqs_dlq_001_similar_name_is_not_a_reference if {
	doc := {
		"resource_changes": [dlq_queue_change("dlq", {"name": "tp-prod-orders-jobs-dlq"}, {"arn": true})],
		"configuration": {"root_module": {"module_calls": {"jobs": {"module": {"resources": [
			{"address": "aws_sqs_queue.dlq", "type": "aws_sqs_queue", "name": "dlq", "expressions": {}},
			{"address": "aws_sqs_queue.this", "type": "aws_sqs_queue", "name": "this", "expressions": {
				"redrive_policy": {"references": ["aws_sqs_queue.dlq_archive[0].arn", "aws_sqs_queue.dlq_archive[0]"]},
			}},
		]}}}}},
	}
	"SQS-DLQ-001" in dlq_rules(doc, 1)
}

test_sqs_dlq_fifo_pair_passes if {
	doc := {
		"resource_changes": [
			dlq_queue_change("dlq", {"name": "tp-prod-orders-settlements-dlq.fifo", "fifo_queue": true}, {"arn": true}),
			dlq_queue_change("this", {"name": "tp-prod-orders-settlements.fifo", "fifo_queue": true}, {"arn": true, "redrive_policy": true}),
		],
		"configuration": dlq_module_config(true),
	}
	not "SQS-DLQ-001" in dlq_rules(doc, 1)
}
