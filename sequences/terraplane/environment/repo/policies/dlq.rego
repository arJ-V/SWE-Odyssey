# Dead-letter queues for paged services: in a tier 0 or tier 1 service (catalog/services.yaml), every
# queue either has a redrive policy, so that a message its consumer keeps failing on moves aside after
# a few receives instead of blocking or being retried until it expires, or is itself a dead-letter queue.
# A tier 2 service may run a queue without one (its owner decides; the service page says why).
package main

import data.lib.catalog
import data.lib.plan
import rego.v1

deny contains result if {
	catalog.paged
	some rc in plan.planned
	rc.type == "aws_sqs_queue"
	not dlq_redrives(rc)
	not dlq_target(rc)
	result := {
		"msg": sprintf("queue of a tier %d service has no dead-letter queue (no redrive_policy)", [catalog.tier]),
		"rule": "SQS-DLQ-001",
		"address": rc.address,
	}
}

dlq_redrives(queue) if {
	policy := plan.after(queue).redrive_policy
	is_string(policy)
	policy != ""
}

# The target's ARN is known only after apply when both queues are new.
dlq_redrives(queue) if object.get(plan.unknown(queue), "redrive_policy", false) == true

# A dead-letter queue: another queue's redrive policy in the same module refers to it ...
dlq_target(queue) if {
	some res in object.get(plan.config_module(queue), "resources", [])
	res.type == "aws_sqs_queue"
	some ref in object.get(object.get(res.expressions, "redrive_policy", {}), "references", [])
	dlq_names(ref, queue)
}

# ... or names its ARN (known for queues that exist) ...
dlq_target(queue) if {
	arn := plan.after(queue).arn
	is_string(arn)
	some other in input.resource_changes
	other.type == "aws_sqs_queue"
	policy := object.get(plan.after(other), "redrive_policy", "")
	is_string(policy)
	policy != ""
	json.unmarshal(policy).deadLetterTargetArn == arn
}

# ... or it says which queues may use it as one.
dlq_target(queue) if {
	allow := plan.after(queue).redrive_allow_policy
	is_string(allow)
	allow != ""
	json.unmarshal(allow).redrivePermission in {"byQueue", "allowAll"}
}

# A reference to the queue resource itself: aws_sqs_queue.<name>, with an index or an attribute after
# it, and not a longer name that merely starts the same way.
dlq_names(ref, queue) if ref == sprintf("%s.%s", [queue.type, queue.name])

dlq_names(ref, queue) if startswith(ref, sprintf("%s.%s.", [queue.type, queue.name]))

dlq_names(ref, queue) if startswith(ref, sprintf("%s.%s[", [queue.type, queue.name]))
