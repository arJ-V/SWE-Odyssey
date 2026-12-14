# Data classes: a resource that carries a data-class tag names one of the four classes, and a store
# classed restricted is encrypted with a customer-managed KMS key (an AWS-managed key's policy cannot be
# narrowed, so anyone the service lets read may decrypt). See policies/README.md, "Data classes".
package main

import data.lib.classes
import data.lib.plan
import rego.v1

deny contains result if {
	some rc in plan.planned
	value := classes.of(rc)
	not value in classes.known
	result := {
		"msg": sprintf("data-class %q is not one of %s", [value, concat(", ", classes.names)]),
		"rule": "DATA-001",
		"address": rc.address,
	}
}

deny contains result if {
	some rc in plan.planned
	classes.is_restricted(rc)
	kind := class_store_key(rc)
	kind != "customer"
	result := {
		"msg": sprintf("classed restricted but encrypted with %s", [class_key_words[kind]]),
		"rule": "DATA-002",
		"address": rc.address,
	}
}

class_key_words := {"aws": "an AWS-managed key", "none": "no KMS key"}

# How each kind of store names its key. A type not listed here holds no data of its own.
class_store_key(rc) := classes.key_kind(rc, "kms_master_key_id") if rc.type in {"aws_sns_topic", "aws_sqs_queue"}

# A String parameter is not encrypted at all; a SecureString one without key_id uses alias/aws/ssm.
class_store_key(rc) := "none" if {
	rc.type == "aws_ssm_parameter"
	object.get(plan.after(rc), "type", "String") != "SecureString"
}

class_store_key(rc) := classes.key_kind(rc, "key_id") if {
	rc.type == "aws_ssm_parameter"
	object.get(plan.after(rc), "type", "String") == "SecureString"
}

# A table is encrypted with an AWS-owned key unless server_side_encryption names a KMS key.
class_store_key(rc) := "customer" if {
	rc.type == "aws_dynamodb_table"
	class_table_cmk(rc)
}

class_store_key(rc) := "aws" if {
	rc.type == "aws_dynamodb_table"
	not class_table_cmk(rc)
}

class_table_cmk(rc) if {
	some sse in object.get(plan.after(rc), "server_side_encryption", [])
	sse.enabled == true
	is_string(sse.kms_key_arn)
	sse.kms_key_arn != ""
	not classes.aws_managed(sse.kms_key_arn)
}

class_table_cmk(rc) if {
	some sse in object.get(plan.after(rc), "server_side_encryption", [])
	sse.enabled == true
	some unknown in object.get(plan.unknown(rc), "server_side_encryption", [])
	object.get(unknown, "kms_key_arn", false) == true
}

# A bucket's key is in its encryption configuration: a separate resource since bucket/v2.0 (related to
# the bucket through the configuration, as for the public access block), inline in bucket/v1.x.
class_store_key(rc) := "customer" if {
	rc.type == "aws_s3_bucket"
	class_bucket_cmk(rc)
}

class_store_key(rc) := "aws" if {
	rc.type == "aws_s3_bucket"
	not class_bucket_cmk(rc)
}

class_bucket_cmk(bucket) if {
	some sse in plan.bucket_sub_resources(bucket, "aws_s3_bucket_server_side_encryption_configuration")
	some rule in object.get(plan.after(sse), "rule", [])
	some sse_default in object.get(rule, "apply_server_side_encryption_by_default", [])
	class_cmk_known(sse_default)
}

# The key ARN comes from another resource (the environment's data key, looked up by alias), so the
# plan knows it only after apply.
class_bucket_cmk(bucket) if {
	some sse in plan.bucket_sub_resources(bucket, "aws_s3_bucket_server_side_encryption_configuration")
	some i, rule in object.get(plan.after(sse), "rule", [])
	some j, sse_default in object.get(rule, "apply_server_side_encryption_by_default", [])
	sse_default.sse_algorithm in {"aws:kms", "aws:kms:dsse"}
	plan.unknown(sse).rule[i].apply_server_side_encryption_by_default[j].kms_master_key_id == true
}

class_bucket_cmk(bucket) if {
	some configuration in object.get(plan.after(bucket), "server_side_encryption_configuration", [])
	some rule in object.get(configuration, "rule", [])
	some sse_default in object.get(rule, "apply_server_side_encryption_by_default", [])
	class_cmk_known(sse_default)
}

class_bucket_cmk(bucket) if {
	some i, configuration in object.get(plan.after(bucket), "server_side_encryption_configuration", [])
	some j, rule in object.get(configuration, "rule", [])
	some k, sse_default in object.get(rule, "apply_server_side_encryption_by_default", [])
	sse_default.sse_algorithm in {"aws:kms", "aws:kms:dsse"}
	unknown := plan.unknown(bucket).server_side_encryption_configuration[i].rule[j]
	unknown.apply_server_side_encryption_by_default[k].kms_master_key_id == true
}

class_cmk_known(sse_default) if {
	sse_default.sse_algorithm in {"aws:kms", "aws:kms:dsse"}
	is_string(sse_default.kms_master_key_id)
	sse_default.kms_master_key_id != ""
	not classes.aws_managed(sse_default.kms_master_key_id)
}
