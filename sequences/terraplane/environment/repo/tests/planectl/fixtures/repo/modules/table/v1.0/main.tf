variable "name" {
  type = string
}

resource "aws_dynamodb_table" "this" {
  name         = var.name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"

  attribute {
    name = "id"
    type = "S"
  }

  lifecycle {
    ignore_changes = [deletion_protection_enabled, point_in_time_recovery]
  }
}

output "arn" {
  value = aws_dynamodb_table.this.arn
}
