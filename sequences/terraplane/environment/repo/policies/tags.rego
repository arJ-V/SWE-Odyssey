# Tags: every resource that takes tags carries env, service and owner, and they are the stack's
# environment, the stack's service and the catalog's owner of that service. Tags come from the
# context module (modules/context/v1.0); see docs/adr/0002-catalog-and-context.md.
package main

import data.lib.plan
import rego.v1

required_tags := ["env", "service", "owner"]

deny contains result if {
	some rc in plan.planned
	plan.taggable(rc)
	some key in required_tags
	not plan.has_tag(rc, key)
	result := {
		"msg": sprintf("lacks the %s tag", [key]),
		"rule": "TAG-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	value := plan.known_tag(rc, "env")
	value != data.stack.env
	result := {
		"msg": sprintf("env tag %q is not the stack's environment %q", [value, data.stack.env]),
		"rule": "TAG-002",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	value := plan.known_tag(rc, "service")
	value != data.stack.service
	result := {
		"msg": sprintf("service tag %q is not the stack's service %q", [value, data.stack.service]),
		"rule": "TAG-002",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	value := plan.known_tag(rc, "owner")
	not catalog_owner(value)
	result := {
		"msg": sprintf("owner does not match the catalog entry for %s", [data.stack.service]),
		"rule": "TAG-002",
		"address": rc.address,
	}
}

catalog_owner(value) if data.catalog.services[data.stack.service].owner == value
