# Table, v2: an on-demand DynamoDB table named <name_prefix>-<purpose>, tagged from the context.

resource "aws_dynamodb_table" "this" {
  name         = "${var.context.name_prefix}-${var.purpose}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = var.hash_key.name
  range_key    = var.range_key == null ? null : var.range_key.name
  tags         = var.context.tags

  attribute {
    name = var.hash_key.name
    type = var.hash_key.type
  }

  dynamic "attribute" {
    for_each = var.range_key == null ? [] : [var.range_key]
    content {
      name = attribute.value.name
      type = attribute.value.type
    }
  }

  lifecycle {
    ignore_changes = [deletion_protection_enabled, point_in_time_recovery]
  }
}
