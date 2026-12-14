# Queues: every queue is encrypted at rest, with SQS-managed keys or a KMS key.
package main

import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_sqs_queue"
	not encrypted(rc)
	result := {
		"msg": "queue is not encrypted (neither SQS-managed nor a KMS key)",
		"rule": "SQS-SSE-001",
		"address": rc.address,
	}
}

encrypted(rc) if plan.after(rc).sqs_managed_sse_enabled == true

encrypted(rc) if object.get(plan.unknown(rc), "sqs_managed_sse_enabled", false) == true

encrypted(rc) if {
	key := plan.after(rc).kms_master_key_id
	is_string(key)
	key != ""
}

encrypted(rc) if object.get(plan.unknown(rc), "kms_master_key_id", false) == true
