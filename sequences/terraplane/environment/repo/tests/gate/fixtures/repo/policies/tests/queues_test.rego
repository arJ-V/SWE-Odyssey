package main

import rego.v1

fixture_queue(sse) := {"resource_changes": [{
	"address": "aws_sqs_queue.q", "type": "aws_sqs_queue",
	"change": {"actions": ["create"], "after": {"sqs_managed_sse_enabled": sse}},
}]}

test_fix_sqs_001_unencrypted if {
	some r in deny with input as fixture_queue(false)
	r.rule == "FIX-SQS-001"
}

test_fix_sqs_001_encrypted_passes if {
	count(deny) == 0 with input as fixture_queue(true)
}
