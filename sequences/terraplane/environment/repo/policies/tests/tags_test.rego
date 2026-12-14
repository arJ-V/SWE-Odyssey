package main

import rego.v1

tags_stack := {"env": "dev", "service": "reports"}

tags_catalog := {"services": {"reports": {"owner": "team-analytics"}}}

tags_queue(change) := {"resource_changes": [{
	"address": "module.jobs.aws_sqs_queue.this",
	"module_address": "module.jobs",
	"mode": "managed",
	"type": "aws_sqs_queue",
	"name": "this",
	"change": object.union({"actions": ["create"], "after_unknown": {}}, change),
}]}

tags_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as tags_stack
		with data.catalog as tags_catalog
}

test_tag_001_missing_owner if {
	"TAG-001" in tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true,
		"tags_all": {"env": "dev", "service": "reports"}}}))
}

test_tag_001_unknown_tags_count_as_present if {
	rules := tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true},
		"after_unknown": {"tags": true, "tags_all": true}}))
	not "TAG-001" in rules
	not "TAG-002" in rules
}

test_tag_001_untagged_resource if {
	"TAG-001" in tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true,
		"tags": null}, "after_unknown": {"tags_all": true}}))
}

test_tag_002_other_environment if {
	"TAG-002" in tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true,
		"tags_all": {"env": "prod", "service": "reports", "owner": "team-analytics"}}}))
}

test_tag_002_owner_not_in_catalog if {
	"TAG-002" in tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true,
		"tags_all": {"env": "dev", "service": "reports", "owner": "analytics"}}}))
}

test_tags_from_the_catalog_pass if {
	count(tags_rules(tags_queue({"after": {"name": "tp-dev-reports-jobs", "sqs_managed_sse_enabled": true,
		"tags_all": {"env": "dev", "service": "reports", "owner": "team-analytics"}}}))) == 0
}
