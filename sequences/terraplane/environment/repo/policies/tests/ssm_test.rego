package main

import rego.v1

ssm_parameter(name, after) := {"resource_changes": [{
	"address": "module.config.aws_ssm_parameter.this[\"ledger-table\"]", "module_address": "module.config",
	"mode": "managed", "type": "aws_ssm_parameter", "name": "this", "index": "ledger-table",
	"change": {"actions": ["create"], "after": object.union({"name": name, "type": "String", "value": "tp-dev-orders-ledger",
		"tags_all": {"env": "dev", "service": "orders", "owner": "team-orders"}}, after),
		"after_unknown": {"arn": true, "id": true, "version": true}},
}]}

ssm_findings(doc) := found if {
	found := {r | some r in deny; startswith(r.rule, "SSM-")} with input as doc
		with data.stack as {"env": "dev", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 1}}}
}

ssm_rules(doc) := {r.rule | some r in ssm_findings(doc)}

# --- SSM-NAME-001 ------------------------------------------------------------------------------------

test_ssm_name_001_outside_the_house_tree if {
	some finding in ssm_findings(ssm_parameter("/orders/ledger-table", {}))
	finding.rule == "SSM-NAME-001"
	finding.msg == "parameter /orders/ledger-table is not under /tp/dev/orders/"
}

test_ssm_name_001_another_environment if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/prod/orders/ledger-table", {}))
}

test_ssm_name_001_another_service if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/dev/payments/ledger-table", {}))
}

test_ssm_name_001_service_prefix_must_end_at_a_slash if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/dev/orders-archive/ledger-table", {}))
}

test_ssm_name_001_without_a_leading_slash if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("tp/dev/orders/ledger-table", {}))
}

test_ssm_name_001_uppercase_segment if {
	some finding in ssm_findings(ssm_parameter("/tp/dev/orders/config/LedgerTable", {}))
	finding.rule == "SSM-NAME-001"
	finding.msg == `parameter /tp/dev/orders/config/LedgerTable: "LedgerTable" is not lowercase words joined by hyphens`
}

test_ssm_name_001_underscores if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/dev/orders/ledger_table", {}))
}

test_ssm_name_001_empty_segment if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/dev/orders/config//ledger-table", {}))
}

test_ssm_name_001_trailing_slash if {
	"SSM-NAME-001" in ssm_rules(ssm_parameter("/tp/dev/orders/config/", {}))
}

test_ssm_house_names_pass if {
	every name in ["/tp/dev/orders/release", "/tp/dev/orders/model-version", "/tp/dev/orders/config/ledger-table",
		"/tp/dev/orders/limits/v2/max-items"] {
		count(ssm_findings(ssm_parameter(name, {}))) == 0
	}
}

test_ssm_name_known_after_apply_is_not_judged if {
	doc := ssm_parameter("/tp/dev/orders/release", {})
	unknown := object.union(doc.resource_changes[0], {"change": {"after": {"name": null}, "after_unknown": {"name": true}}})
	count(ssm_findings({"resource_changes": [unknown]})) == 0
}

# --- SSM-SEC-001 -------------------------------------------------------------------------------------

ssm_classed(class, type) := ssm_parameter("/tp/dev/orders/webhook-secret", {"type": type,
	"tags_all": {"env": "dev", "service": "orders", "owner": "team-orders", "data-class": class}})

test_ssm_sec_001_confidential_string if {
	some finding in ssm_findings(ssm_classed("confidential", "String"))
	finding.rule == "SSM-SEC-001"
	finding.msg == "parameter classed confidential is a String, not a SecureString"
}

test_ssm_sec_001_restricted_string_list if {
	"SSM-SEC-001" in ssm_rules(ssm_classed("restricted", "StringList"))
}

test_ssm_confidential_secure_string_passes if {
	not "SSM-SEC-001" in ssm_rules(ssm_classed("confidential", "SecureString"))
}

test_ssm_internal_string_passes if {
	not "SSM-SEC-001" in ssm_rules(ssm_classed("internal", "String"))
}
