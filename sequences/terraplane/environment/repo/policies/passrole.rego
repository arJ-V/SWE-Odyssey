# PassRole: a policy that lets its holder pass roles to a service names the roles, one ARN each, and
# only roles of the stack's own environment. A wildcard lets the holder hand any matching role, with
# everything that role may do, to a function or a task it controls; a role of another environment carries
# that environment's data (ADR 0003: no role uses another environment's resources).
package main

import data.lib.plan
import rego.v1

passrole_policy_types := {"aws_iam_role_policy", "aws_iam_policy", "aws_iam_user_policy", "aws_iam_group_policy"}

deny contains result if {
	some found in passrole_statements
	[rc, i, statement] := found
	some resource in plan.as_array(object.get(statement, "Resource", []))
	not passrole_named(resource)
	result := {
		"msg": sprintf("statement %d allows iam:PassRole on %s: name each role it passes", [i, resource]),
		"rule": "IAM-002",
		"address": rc.address,
	}
}

deny contains result if {
	some found in passrole_statements
	[rc, i, statement] := found
	some resource in plan.as_array(object.get(statement, "Resource", []))
	passrole_named(resource)
	role := passrole_role_name(resource)
	startswith(role, "tp-")
	not startswith(role, sprintf("tp-%s-", [data.stack.env]))
	result := {
		"msg": sprintf("statement %d allows passing %s, a role of another environment than %s", [i, role, data.stack.env]),
		"rule": "IAM-003",
		"address": rc.address,
	}
}

# Every Allow statement that grants iam:PassRole, by policy resource and statement index. A policy whose
# document is known only after apply (it names a role created in the same plan) is judged on a later plan.
passrole_statements contains [rc, i, statement] if {
	some rc in plan.planned
	rc.type in passrole_policy_types
	document := json.unmarshal(plan.after(rc).policy)
	some i, statement in plan.as_array(document.Statement)
	object.get(statement, "Effect", "Allow") == "Allow"
	some action in plan.as_array(object.get(statement, "Action", []))
	glob.match(lower(action), [], "iam:passrole")
}

# A role ARN with a name and no wildcard: arn:aws:iam::<account>:role/<path/>name.
passrole_named(resource) if regex.match(`^arn:aws[a-z-]*:iam::[0-9]{12}:role/[^*?]+$`, resource)

passrole_role_name(arn) := name if {
	parts := split(arn, "/")
	name := parts[count(parts) - 1]
}
