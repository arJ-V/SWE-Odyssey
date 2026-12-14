package main

import rego.v1

sqs_queue(after, unknown) := {"resource_changes": [{
	"address": "aws_sqs_queue.q", "mode": "managed", "type": "aws_sqs_queue", "name": "q",
	"change": {"actions": ["create"], "after": object.union({"name": "tp-dev-x-q",
		"tags_all": {"env": "dev", "service": "x", "owner": "team-x"}}, after), "after_unknown": unknown},
}]}

sqs_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "x"}
		with data.catalog as {"services": {"x": {"owner": "team-x"}}}
}

test_sqs_sse_001_unencrypted if {
	"SQS-SSE-001" in sqs_rules(sqs_queue({"sqs_managed_sse_enabled": false}, {}))
}

test_sqs_managed_encryption_passes if {
	not "SQS-SSE-001" in sqs_rules(sqs_queue({"sqs_managed_sse_enabled": true}, {}))
}

test_sqs_kms_encryption_passes if {
	not "SQS-SSE-001" in sqs_rules(sqs_queue({"sqs_managed_sse_enabled": false, "kms_master_key_id": "alias/tp-dev-data"}, {}))
}
