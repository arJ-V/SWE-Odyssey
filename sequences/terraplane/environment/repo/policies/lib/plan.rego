# Helpers over OpenTofu's plan JSON (`tofu show -json`), shared by the rules in policies/.
package lib.plan

import rego.v1

# Resource changes that create or update a managed resource (a replacement creates one).
planned contains rc if {
	some rc in input.resource_changes
	object.get(rc, "mode", "managed") == "managed"
	some action in rc.change.actions
	action in {"create", "update"}
}

after(rc) := object.get(rc.change, "after", {}) if rc.change.after != null

after(rc) := {} if rc.change.after == null

unknown(rc) := object.get(rc.change, "after_unknown", {})

# Whether the resource type takes tags: tags_all is in its planned values, known or not.
taggable(rc) if "tags_all" in object.keys(after(rc))

taggable(rc) if object.get(unknown(rc), "tags_all", false) != false

# A tag counts as present when its value is known, or when it is unknown at plan time (OpenTofu marks
# a whole map unknown as soon as one value in it is unknown). When tags_all is unknown, the configured
# tags decide: provider 5.82.2 plans an untagged resource with tags = null and tags_all unknown, and
# no stack sets provider default_tags.
has_tag(rc, key) if {
	tags_all := object.get(after(rc), "tags_all", {})
	is_object(tags_all)
	value := object.get(tags_all, key, null)
	value != null
}

has_tag(rc, key) if {
	tags_all_unknown(rc)
	value := configured_tag(rc, key)
	value != null
}

has_tag(rc, key) if {
	tags_all_unknown(rc)
	object.get(unknown(rc), "tags", false) == true
}

has_tag(rc, key) if {
	tags_all_unknown(rc)
	tags_unknown := object.get(unknown(rc), "tags", {})
	is_object(tags_unknown)
	tags_unknown[key] == true
}

has_tag(rc, key) if {
	partly := object.get(unknown(rc), "tags_all", {})
	is_object(partly)
	partly[key] == true
}

tags_all_unknown(rc) if object.get(unknown(rc), "tags_all", false) == true

known_tag(rc, key) := value if {
	tags_all := object.get(after(rc), "tags_all", {})
	is_object(tags_all)
	value := object.get(tags_all, key, null)
	is_string(value)
}

known_tag(rc, key) := value if {
	tags_all_unknown(rc)
	value := configured_tag(rc, key)
	is_string(value)
}

configured_tag(rc, key) := value if {
	tags := object.get(after(rc), "tags", {})
	is_object(tags)
	value := object.get(tags, key, null)
}

# The configuration of the module that holds rc: the root module, or module_calls[...].module.
config_module(rc) := input.configuration.root_module if not rc.module_address

config_module(rc) := object.get(input.configuration.root_module, config_path(rc.module_address), {}) if rc.module_address

config_path(address) := [step |
	some name in module_names(address)
	some step in ["module_calls", name, "module"]
]

module_names(address) := [regex.replace(part, `\[.*\]$`, "") |
	some i, part in split(address, ".")
	i % 2 == 1
]

same_module(a, b) if object.get(a, "module_address", "") == object.get(b, "module_address", "")

refers_to(refs, type, name) if {
	some ref in refs
	startswith(ref, sprintf("%s.%s", [type, name]))
}

# Planned changes of the resources of a given type that point at a bucket by its own configuration
# (`bucket = aws_s3_bucket.<name>.id`), in the bucket's module. A new bucket's id is unknown at plan
# time, so the relation is read from the configuration, not from the values.
bucket_sub_resources(bucket, type) := {rc |
	some res in object.get(config_module(bucket), "resources", [])
	res.type == type
	refers_to(object.get(object.get(res.expressions, "bucket", {}), "references", []), bucket.type, bucket.name)
	some rc in input.resource_changes
	same_module(rc, bucket)
	rc.type == type
	rc.name == res.name
}

as_array(x) := x if is_array(x)

as_array(x) := [x] if not is_array(x)
