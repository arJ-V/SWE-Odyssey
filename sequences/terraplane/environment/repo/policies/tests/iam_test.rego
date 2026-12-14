package main

import rego.v1

iam_policy(document) := {"resource_changes": [{
	"address": "module.renderer.aws_iam_role_policy.this[\"main\"]", "module_address": "module.renderer",
	"mode": "managed", "type": "aws_iam_role_policy", "name": "this", "index": "main",
	"change": {"actions": ["create"], "after": {"name": "main", "policy": json.marshal(document)}, "after_unknown": {}},
}]}

iam_findings(doc) := found if {
	found := {r | some r in deny; r.rule == "IAM-001"} with input as doc
		with data.stack as {"env": "dev", "service": "reports"}
		with data.catalog as {"services": {"reports": {"owner": "team-analytics"}}}
}

test_iam_001_service_wildcard_on_everything if {
	some finding in iam_findings(iam_policy({"Version": "2012-10-17", "Statement": [
		{"Effect": "Allow", "Action": ["sqs:ReceiveMessage"], "Resource": ["arn:aws:sqs:us-east-1:000000000000:q"]},
		{"Effect": "Allow", "Action": "sqs:*", "Resource": "*"},
	]}))
	finding.msg == "statement 1 allows sqs:* on *"
}

test_iam_scoped_statements_pass if {
	count(iam_findings(iam_policy({"Version": "2012-10-17", "Statement": [
		{"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": ["arn:aws:s3:::tp-dev-x-000000000000/*"]},
	]}))) == 0
}
