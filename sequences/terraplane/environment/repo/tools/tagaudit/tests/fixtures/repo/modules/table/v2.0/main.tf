variable "context" {
  type = any
}

variable "purpose" {
  type = string
}

resource "aws_dynamodb_table" "this" {
  name = "${var.context.name_prefix}-${var.purpose}"
  tags = var.context.tags
}
