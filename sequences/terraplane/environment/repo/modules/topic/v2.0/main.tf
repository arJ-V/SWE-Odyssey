# Topic, v2: <name_prefix>-<purpose>, tagged from the context.

resource "aws_sns_topic" "this" {
  name         = "${var.context.name_prefix}-${var.purpose}"
  display_name = var.display_name
  tags         = var.context.tags
}
