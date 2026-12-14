# Queue, v2: <name_prefix>-<purpose>, encrypted with SQS-managed keys, with a dead-letter queue
# <queue>-dlq unless dlq = null, and optionally subscribed to an SNS topic.

locals {
  name = "${var.context.name_prefix}-${var.purpose}"
}

resource "aws_sqs_queue" "dlq" {
  count                     = var.dlq == null ? 0 : 1
  name                      = "${local.name}-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
  tags                      = var.context.tags
}

resource "aws_sqs_queue" "this" {
  name                       = local.name
  visibility_timeout_seconds = var.visibility_timeout
  message_retention_seconds  = var.retention_seconds
  sqs_managed_sse_enabled    = true
  tags                       = var.context.tags

  redrive_policy = var.dlq == null ? null : jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[0].arn
    maxReceiveCount     = var.dlq.max_receive_count
  })
}

resource "aws_sns_topic_subscription" "this" {
  count                = var.subscription == null ? 0 : 1
  topic_arn            = var.subscription.topic_arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.this.arn
  raw_message_delivery = true
}

resource "aws_sqs_queue_policy" "this" {
  count     = var.subscription == null ? 0 : 1
  queue_url = aws_sqs_queue.this.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowTopic"
      Effect    = "Allow"
      Principal = { Service = "sns.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.this.arn
      Condition = { ArnEquals = { "aws:SourceArn" = var.subscription.topic_arn } }
    }]
  })
}
