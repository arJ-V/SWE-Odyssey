package main

import rego.v1

naming_bucket(after) := {"resource_changes": [{
	"address": "aws_s3_bucket.b", "mode": "managed", "type": "aws_s3_bucket", "name": "b",
	"change": {"actions": ["create"], "after": after, "after_unknown": {}},
}]}

naming_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "x"}
		with data.catalog as {"services": {"x": {"owner": "team-x"}}}
}

test_name_001_without_prefix if {
	"NAME-001" in naming_rules(naming_bucket({"bucket": "reports-output-000000000000"}))
}

test_name_with_prefix_passes if {
	not "NAME-001" in naming_rules(naming_bucket({"bucket": "tp-dev-x-output-000000000000"}))
}

test_unknown_name_is_not_judged if {
	not "NAME-001" in naming_rules(naming_bucket({}))
}
