# Queue, v1: an SQS queue (and by default its dead-letter queue) whose names end in the region, and
# optionally a subscription to an SNS topic. Encrypted with SQS-managed keys.

data "aws_region" "current" {}

locals {
  region = data.aws_region.current.name
}

resource "aws_sqs_queue" "dead_letter" {
  count                     = var.dead_letter ? 1 : 0
  name                      = "${var.name}-dlq-${local.region}"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
  tags                      = var.tags
}

resource "aws_sqs_queue" "queue" {
  name                       = "${var.name}-${local.region}"
  visibility_timeout_seconds = var.visibility_timeout
  message_retention_seconds  = var.retention_seconds
  sqs_managed_sse_enabled    = true
  tags                       = var.tags

  redrive_policy = var.dead_letter ? jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letter[0].arn
    maxReceiveCount     = var.max_receive_count
  }) : null

  lifecycle {
    ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]
  }
}

resource "aws_sns_topic_subscription" "sub" {
  count                = var.subscribe ? 1 : 0
  topic_arn            = var.subscribe_topic_arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.queue.arn
  raw_message_delivery = true

  lifecycle {
    ignore_changes = [filter_policy]
  }
}

resource "aws_sqs_queue_policy" "allow_topic" {
  count     = var.subscribe ? 1 : 0
  queue_url = aws_sqs_queue.queue.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowTopic"
      Effect    = "Allow"
      Principal = { Service = "sns.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.queue.arn
      Condition = { ArnEquals = { "aws:SourceArn" = var.subscribe_topic_arn } }
    }]
  })
}
