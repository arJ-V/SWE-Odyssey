# IAM: no policy document allows every action, or every action of a service, on every resource.
package main

import data.lib.plan
import rego.v1

policy_types := {"aws_iam_role_policy", "aws_iam_policy", "aws_iam_user_policy", "aws_iam_group_policy"}

deny contains result if {
	some rc in plan.planned
	rc.type in policy_types
	document := json.unmarshal(plan.after(rc).policy)
	some i, statement in plan.as_array(document.Statement)
	object.get(statement, "Effect", "Allow") == "Allow"
	some action in plan.as_array(object.get(statement, "Action", []))
	wildcard(action)
	some resource in plan.as_array(object.get(statement, "Resource", []))
	resource == "*"
	result := {
		"msg": sprintf("statement %d allows %s on *", [i, action]),
		"rule": "IAM-001",
		"address": rc.address,
	}
}

wildcard(action) if action == "*"

wildcard(action) if endswith(action, ":*")
