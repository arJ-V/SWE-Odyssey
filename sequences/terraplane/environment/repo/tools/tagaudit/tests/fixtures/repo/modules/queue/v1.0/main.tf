variable "name" {
  type = string
}

variable "tags" {
  type = map(string)
}

resource "aws_sqs_queue" "queue" {
  name = var.name
  tags = var.tags
}
