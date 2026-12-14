package main

import rego.v1

passrole_policy(statements) := {"resource_changes": [{
	"address": "module.trigger.aws_iam_role_policy.this[\"run\"]", "module_address": "module.trigger",
	"mode": "managed", "type": "aws_iam_role_policy", "name": "this", "index": "run",
	"change": {"actions": ["create"], "after": {"name": "run",
		"policy": json.marshal({"Version": "2012-10-17", "Statement": statements})}, "after_unknown": {"id": true, "role": true}},
}]}

passrole_findings(doc) := found if {
	found := {r | some r in deny; r.rule in {"IAM-002", "IAM-003"}} with input as doc
		with data.stack as {"env": "prod", "service": "orders"}
		with data.catalog as {"services": {"orders": {"owner": "team-orders", "tier": 1}}}
}

passrole_rules(doc) := {r.rule | some r in passrole_findings(doc)}

passrole_task_role := "arn:aws:iam::000000000000:role/tp-prod-orders-worker"

passrole_run_task := {"Effect": "Allow", "Action": ["ecs:RunTask"],
	"Resource": ["arn:aws:ecs:us-east-1:000000000000:task-definition/tp-prod-orders-worker:*"]}

# --- IAM-002 -----------------------------------------------------------------------------------------

test_iam_002_pass_any_role if {
	some finding in passrole_findings(passrole_policy([passrole_run_task, {"Effect": "Allow", "Action": "iam:PassRole", "Resource": "*"}]))
	finding.rule == "IAM-002"
	finding.msg == "statement 1 allows iam:PassRole on *: name each role it passes"
}

test_iam_002_role_name_pattern if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": ["iam:PassRole"],
		"Resource": ["arn:aws:iam::000000000000:role/tp-prod-orders-*"]}]))
}

test_iam_002_action_pattern_that_includes_pass_role if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": ["iam:Pass*"],
		"Resource": ["arn:aws:iam::000000000000:role/*"]}]))
}

test_iam_002_any_iam_action if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "iam:*",
		"Resource": "arn:aws:iam::000000000000:role/tp-prod-orders-?orker"}]))
}

test_iam_002_action_case_does_not_matter if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "IAM:passrole", "Resource": "*"}]))
}

test_iam_002_one_named_role_does_not_cover_a_wildcard_beside_it if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": [passrole_task_role, "arn:aws:iam::000000000000:role/*"]}]))
}

test_iam_002_not_a_role_arn if {
	"IAM-002" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:user/deployer"}]))
}

test_passrole_named_role_with_condition_passes if {
	count(passrole_findings(passrole_policy([passrole_run_task, {"Effect": "Allow", "Action": ["iam:PassRole"],
		"Resource": [passrole_task_role],
		"Condition": {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}}]))) == 0
}

test_passrole_named_role_on_a_path_passes if {
	count(passrole_findings(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:role/service/tp-prod-orders-worker"}]))) == 0
}

test_passrole_deny_statements_are_not_judged if {
	count(passrole_findings(passrole_policy([{"Effect": "Deny", "Action": "iam:PassRole", "Resource": "*"}]))) == 0
}

test_passrole_other_iam_actions_are_not_judged if {
	count(passrole_findings(passrole_policy([{"Effect": "Allow", "Action": ["iam:GetRole", "iam:ListRoles"], "Resource": "*"}]))) == 0
}

test_passrole_policy_known_after_apply_is_not_judged if {
	doc := {"resource_changes": [{
		"address": "module.trigger.aws_iam_role_policy.this[\"run\"]", "module_address": "module.trigger",
		"mode": "managed", "type": "aws_iam_role_policy", "name": "this", "index": "run",
		"change": {"actions": ["create"], "after": {"name": "run"}, "after_unknown": {"policy": true, "role": true}},
	}]}
	count(passrole_findings(doc)) == 0
}

# --- IAM-003 -----------------------------------------------------------------------------------------

test_iam_003_role_of_another_environment if {
	some finding in passrole_findings(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:role/tp-dev-orders-worker"}]))
	finding.rule == "IAM-003"
	finding.msg == "statement 0 allows passing tp-dev-orders-worker, a role of another environment than prod"
}

test_iam_003_prefix_must_end_at_the_environment if {
	"IAM-003" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:role/tp-production-orders-worker"}]))
}

test_iam_003_role_of_another_service_in_the_environment_passes if {
	not "IAM-003" in passrole_rules(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:role/tp-prod-payments-worker"}]))
}

test_iam_003_roles_outside_the_house_pattern_are_not_judged if {
	count(passrole_findings(passrole_policy([{"Effect": "Allow", "Action": "iam:PassRole",
		"Resource": "arn:aws:iam::000000000000:role/ecsTaskExecutionRole"}]))) == 0
}
