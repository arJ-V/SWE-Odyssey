resource "aws_sns_topic" "this" {
  name = "${var.context.name_prefix}-${var.purpose}"
  tags = merge(var.context.tags, { "data-class" = var.data_class })
}
