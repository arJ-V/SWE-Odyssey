# Data classes (policies/README.md, "Data classes"). A store says what it holds with a data-class tag,
# which the house modules that take a `data_class` input add to the context's tags. The class decides
# how the store is protected; the rules that read it are in data_class.rego, sns.rego and ssm.rego.
package lib.classes

import data.lib.plan
import rego.v1

tag := "data-class"

# In order of sensitivity.
names := ["public", "internal", "confidential", "restricted"]

known := {name | some name in names}

# Classes whose stores are encrypted with a KMS key, and whose parameters are SecureString.
sensitive := {"confidential", "restricted"}

# The resource's class, when it carries the tag and the plan knows its value.
of(rc) := value if value := plan.known_tag(rc, tag)

is_sensitive(rc) if of(rc) in sensitive

is_restricted(rc) if of(rc) == "restricted"

# Keys AWS manages for a service (alias/aws/sns, alias/aws/ssm, ...), by alias or alias ARN. Their key
# policy cannot be changed, so access to the data cannot be narrowed by the key.
aws_managed(key) if startswith(key, "alias/aws/")

aws_managed(key) if contains(key, ":alias/aws/")

# How a KMS key attribute of a planned resource is set:
#   "customer"  a key that is not AWS-managed, or one the plan only knows after apply because the
#               configuration sets it from another resource (a key, an alias, a remote read)
#   "aws"       an AWS-managed key
#   "none"      no key
key_kind(rc, attribute) := "customer" if {
	key := object.get(plan.after(rc), attribute, null)
	is_string(key)
	key != ""
	not aws_managed(key)
}

key_kind(rc, attribute) := "aws" if {
	key := object.get(plan.after(rc), attribute, null)
	is_string(key)
	aws_managed(key)
}

key_kind(rc, attribute) := "customer" if {
	object.get(plan.unknown(rc), attribute, false) == true
	configured(rc, attribute)
}

key_kind(rc, attribute) := "aws" if {
	object.get(plan.unknown(rc), attribute, false) == true
	not configured(rc, attribute)
}

key_kind(rc, attribute) := "none" if {
	object.get(plan.unknown(rc), attribute, false) != true
	not set_string(plan.after(rc), attribute)
}

set_string(values, attribute) if {
	value := object.get(values, attribute, null)
	is_string(value)
	value != ""
}

# Whether the resource's configuration (in its module) sets the attribute at all. A computed attribute
# the configuration leaves out is unknown at plan time too, and then holds the service's default.
configured(rc, attribute) if {
	some res in object.get(plan.config_module(rc), "resources", [])
	res.type == rc.type
	res.name == rc.name
	attribute in object.keys(object.get(res, "expressions", {}))
}
