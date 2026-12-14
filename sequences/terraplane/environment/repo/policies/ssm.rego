# Parameters: every parameter a stack creates lives under /tp/<env>/<service>/ for the stack's own
# environment and service, below that in lowercase words joined by hyphens; and a parameter classed
# confidential or restricted is a SecureString. Grants on a service's parameters are written on that
# prefix (GetParametersByPath on a tree), so a parameter outside it is either unreadable by the service's
# roles or readable by another service's. See docs/conventions/naming.md and policies/README.md.
package main

import data.lib.catalog
import data.lib.classes
import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_ssm_parameter"
	name := plan.after(rc).name
	is_string(name)
	not startswith(name, catalog.parameter_prefix)
	result := {
		"msg": sprintf("parameter %s is not under %s", [name, catalog.parameter_prefix]),
		"rule": "SSM-NAME-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_ssm_parameter"
	name := plan.after(rc).name
	is_string(name)
	startswith(name, catalog.parameter_prefix)
	some segment in split(trim_prefix(name, catalog.parameter_prefix), "/")
	not regex.match(`^[a-z0-9]+(-[a-z0-9]+)*$`, segment)
	result := {
		"msg": sprintf("parameter %s: %q is not lowercase words joined by hyphens", [name, segment]),
		"rule": "SSM-NAME-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_ssm_parameter"
	classes.is_sensitive(rc)
	parameter_type := object.get(plan.after(rc), "type", "String")
	parameter_type != "SecureString"
	result := {
		"msg": sprintf("parameter classed %s is a %s, not a SecureString", [classes.of(rc), parameter_type]),
		"rule": "SSM-SEC-001",
		"address": rc.address,
	}
}
