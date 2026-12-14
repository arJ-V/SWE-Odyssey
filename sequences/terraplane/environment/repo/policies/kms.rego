# KMS: every symmetric customer-managed key rotates its key material automatically, at least once a year.
# Asymmetric and HMAC keys cannot rotate automatically and are not judged here. See policies/README.md.
package main

import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_kms_key"
	kms_symmetric(rc)
	not kms_rotates(rc)
	result := {
		"msg": "symmetric key without automatic rotation (enable_key_rotation)",
		"rule": "KMS-ROT-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	rc.type == "aws_kms_key"
	kms_rotates(rc)
	days := plan.after(rc).rotation_period_in_days
	is_number(days)
	days > 365
	result := {
		"msg": sprintf("rotates every %d days; at most 365", [days]),
		"rule": "KMS-ROT-001",
		"address": rc.address,
	}
}

kms_symmetric(rc) if kms_spec(rc) == "SYMMETRIC_DEFAULT"

kms_spec(rc) := spec if {
	spec := plan.after(rc).customer_master_key_spec
	is_string(spec)
}

kms_spec(rc) := "SYMMETRIC_DEFAULT" if not is_string(object.get(plan.after(rc), "customer_master_key_spec", null))

kms_rotates(rc) if plan.after(rc).enable_key_rotation == true
