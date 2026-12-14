# Parameter, v2.1: an SSM parameter /tp/<env>/<service>/<purpose> whose value the stack owns. The value
# comes from the caller (a setting, another module's output) and every apply sets it, so a plan shows a
# value that was changed anywhere else. A parameter classed confidential or restricted is a SecureString,
# encrypted with kms_key_id or, for confidential, SSM's AWS-managed key.
#
# A parameter whose value a process writes after the stack has run (a release marker, a key id) is not
# the stack's value: it stays on param/v2.0, which creates the parameter and leaves the value alone.

locals {
  sensitive = contains(["confidential", "restricted"], var.data_class)
  type      = local.sensitive ? "SecureString" : var.type
}

resource "aws_ssm_parameter" "this" {
  name            = "/tp/${var.context.env}/${var.context.service}/${var.purpose}"
  description     = var.description
  type            = local.type
  value           = var.value
  key_id          = local.type == "SecureString" ? var.kms_key_id : null
  tier            = var.tier
  allowed_pattern = var.allowed_pattern
  tags            = merge(var.context.tags, { "data-class" = var.data_class })

  lifecycle {
    precondition {
      condition     = var.data_class != "restricted" || var.kms_key_id != null
      error_message = "A parameter classed restricted is encrypted with a customer-managed key: pass kms_key_id (policies/README.md, DATA-002)."
    }

    precondition {
      condition     = var.allowed_pattern == null || can(regex(coalesce(var.allowed_pattern, ".*"), var.value))
      error_message = "The value does not match allowed_pattern."
    }
  }
}
