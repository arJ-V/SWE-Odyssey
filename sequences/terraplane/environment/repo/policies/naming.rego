# Names: every named bucket, queue, topic, table and role starts with tp- (docs/conventions/naming.md).
package main

import data.lib.plan
import rego.v1

name_attribute := {
	"aws_s3_bucket": "bucket",
	"aws_sqs_queue": "name",
	"aws_sns_topic": "name",
	"aws_dynamodb_table": "name",
	"aws_iam_role": "name",
}

deny contains result if {
	some rc in plan.planned
	attribute := name_attribute[rc.type]
	name := plan.after(rc)[attribute]
	is_string(name)
	not startswith(name, "tp-")
	result := {
		"msg": sprintf("name %q does not start with tp-", [name]),
		"rule": "NAME-001",
		"address": rc.address,
	}
}
