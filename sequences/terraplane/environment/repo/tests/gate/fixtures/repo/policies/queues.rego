# The fixture's one rule: every planned queue is encrypted.
package main

import rego.v1

deny contains result if {
	some rc in input.resource_changes
	rc.type == "aws_sqs_queue"
	not rc.change.after.sqs_managed_sse_enabled
	result := {"msg": "queue is not encrypted", "rule": "FIX-SQS-001", "address": rc.address}
}
