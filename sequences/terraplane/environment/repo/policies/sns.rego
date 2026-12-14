# Topics: a topic classed confidential or restricted (its data-class tag) is encrypted at rest with a KMS
# key. SNS keeps a message only until every subscriber has it, but subscribers that are down keep it for
# days. Restricted topics also need a customer-managed key (DATA-002). See policies/README.md.
package main

import data.lib.classes
import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_sns_topic"
	classes.is_sensitive(rc)
	classes.key_kind(rc, "kms_master_key_id") == "none"
	result := {
		"msg": sprintf("topic classed %s is not encrypted (no kms_master_key_id)", [classes.of(rc)]),
		"rule": "SNS-SSE-001",
		"address": rc.address,
	}
}
