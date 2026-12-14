# Helpers over the data documents planectl passes to conftest with every plan (planectl/policy.py):
# data.catalog.services (catalog/services.yaml), data.catalog.environments (catalog/environments.yaml)
# and data.stack, the env and service of the stack being checked. Rules read the catalog through these
# helpers so that no rule names an environment or a service (docs/adr/0005-policy-gate.md).
package lib.catalog

import rego.v1

# The catalog entry of the stack's service, when the catalog has one.
entry := object.get(object.get(data.catalog, "services", {}), data.stack.service, {})

# The service's tier: 0 platform, 1 money or security, 2 product. Undefined when the entry has none,
# so a rule that depends on the tier says nothing about a service the catalog does not rank.
tier := t if {
	t := entry.tier
	is_number(t)
}

# Tier 0 and tier 1 services page their owners at any hour (catalog/services.yaml, header).
paged if tier <= 1

# The stack's environment is protected (no destroy without a waiver, docs/adr/0003).
protected if {
	some environment in object.get(data.catalog, "environments", [])
	environment.name == data.stack.env
	environment.protected == true
}

# The prefix every v2 name of the stack starts with: tp-<env>-<service>.
name_prefix := sprintf("tp-%s-%s", [data.stack.env, data.stack.service])

# The prefix of every parameter the stack owns: /tp/<env>/<service>/.
parameter_prefix := sprintf("/tp/%s/%s/", [data.stack.env, data.stack.service])
