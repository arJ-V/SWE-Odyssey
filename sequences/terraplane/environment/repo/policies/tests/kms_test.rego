package main

import rego.v1

kms_key(after) := {"resource_changes": [{
	"address": "module.data_key.aws_kms_key.this", "module_address": "module.data_key", "mode": "managed",
	"type": "aws_kms_key", "name": "this",
	"change": {"actions": ["create"], "after": object.union({
		"description": "tp-dev data key", "deletion_window_in_days": 30, "is_enabled": true,
		"key_usage": "ENCRYPT_DECRYPT", "multi_region": false,
		"tags_all": {"env": "dev", "service": "platform", "owner": "team-platform"},
	}, after), "after_unknown": {"arn": true, "id": true, "key_id": true, "policy": true, "rotation_period_in_days": true}},
}]}

kms_rules(doc) := found if {
	found := {r.rule | some r in deny} with input as doc
		with data.stack as {"env": "dev", "service": "platform"}
		with data.catalog as {"services": {"platform": {"owner": "team-platform", "tier": 0}}}
}

test_kms_rot_001_rotation_off if {
	"KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": false, "customer_master_key_spec": "SYMMETRIC_DEFAULT"}))
}

test_kms_rot_001_rotation_not_set if {
	"KMS-ROT-001" in kms_rules(kms_key({"customer_master_key_spec": "SYMMETRIC_DEFAULT"}))
}

test_kms_rot_001_spec_left_to_the_default if {
	"KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": false}))
}

test_kms_rot_001_turned_off_on_an_existing_key if {
	doc := kms_key({"enable_key_rotation": false, "customer_master_key_spec": "SYMMETRIC_DEFAULT"})
	update := object.union(doc.resource_changes[0], {"change": {"actions": ["update"], "after_unknown": {}}})
	"KMS-ROT-001" in kms_rules({"resource_changes": [update]})
}

test_kms_rot_001_rotation_period_over_a_year if {
	doc := kms_key({"enable_key_rotation": true, "customer_master_key_spec": "SYMMETRIC_DEFAULT", "rotation_period_in_days": 730})
	some r in deny with input as doc
		with data.stack as {"env": "dev", "service": "platform"}
		with data.catalog as {"services": {"platform": {"owner": "team-platform"}}}
	r.rule == "KMS-ROT-001"
	r.msg == "rotates every 730 days; at most 365"
}

test_kms_rotating_key_passes if {
	not "KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": true, "customer_master_key_spec": "SYMMETRIC_DEFAULT"}))
}

test_kms_rotating_key_with_a_shorter_period_passes if {
	not "KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": true, "rotation_period_in_days": 180}))
}

test_kms_asymmetric_key_is_not_judged if {
	not "KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": false, "customer_master_key_spec": "RSA_2048",
		"key_usage": "SIGN_VERIFY"}))
}

test_kms_hmac_key_is_not_judged if {
	not "KMS-ROT-001" in kms_rules(kms_key({"enable_key_rotation": false, "customer_master_key_spec": "HMAC_256",
		"key_usage": "GENERATE_VERIFY_MAC"}))
}
