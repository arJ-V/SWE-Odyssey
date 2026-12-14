variable "name" {
  type = string
}

variable "retention_seconds" {
  type    = number
  default = 345600
}

resource "aws_sqs_queue" "dlq" {
  name = "${var.name}-dlq"
}

resource "aws_sqs_queue" "this" {
  name                      = var.name
  message_retention_seconds = var.retention_seconds

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 4
  })

  lifecycle {
    ignore_changes = [
      tags,
      message_retention_seconds,
      redrive_policy,
    ]
  }
}

output "url" {
  value = aws_sqs_queue.this.url
}
