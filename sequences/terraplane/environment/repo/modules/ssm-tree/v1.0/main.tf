# Parameter tree, v1: a set of SSM parameters under one path, /tp/<env>/<service>/<path>/<key>, one per
# entry of `values`. For configuration an application reads in one call at start-up
# (GetParametersByPath on the tree's path) rather than parameter by parameter: the names of the tables
# and topics it uses, limits, feature switches. The stack owns every value (as with param/v2.1); a key
# removed from `values` removes its parameter.
#
# Every parameter of a tree has the tree's data class. Values of different classes are different trees.

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  root      = "/tp/${var.context.env}/${var.context.service}/${var.path}"
  sensitive = contains(["confidential", "restricted"], var.data_class)
  path_arn  = "arn:aws:ssm:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:parameter${local.root}"
}

resource "aws_ssm_parameter" "this" {
  for_each = var.values

  name        = "${local.root}/${each.key}"
  description = var.description == "" ? "" : "${var.description}: ${each.key}"
  type        = local.sensitive ? "SecureString" : "String"
  value       = each.value
  key_id      = local.sensitive ? var.kms_key_id : null
  tier        = "Standard"
  tags        = merge(var.context.tags, { "data-class" = var.data_class })

  lifecycle {
    precondition {
      condition     = var.data_class != "restricted" || var.kms_key_id != null
      error_message = "A tree classed restricted is encrypted with a customer-managed key: pass kms_key_id (policies/README.md, DATA-002)."
    }
  }
}
