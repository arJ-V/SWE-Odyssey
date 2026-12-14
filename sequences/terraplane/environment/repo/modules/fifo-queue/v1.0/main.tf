# FIFO queue, v1: <name_prefix>-<purpose>.fifo, encrypted with SQS-managed keys, with its FIFO dead-letter
# queue <name_prefix>-<purpose>-dlq.fifo, and optionally subscribed to a FIFO SNS topic.
#
# The dead-letter queue is not optional. A FIFO queue delivers a message group in order: a message its
# consumer keeps failing on holds back every later message of its group until it leaves the queue. With a
# dead-letter queue it leaves after max_receive_count receives; without one, only when its retention ends.
# Only this queue may move messages into the dead-letter queue (its redrive allow policy).

locals {
  name     = "${var.context.name_prefix}-${var.purpose}"
  high     = var.throughput == "per-group"
  dlq_name = "${local.name}-dlq.fifo"
}

resource "aws_sqs_queue" "dlq" {
  name                        = local.dlq_name
  fifo_queue                  = true
  content_based_deduplication = var.content_based_deduplication
  deduplication_scope         = local.high ? "messageGroup" : "queue"
  fifo_throughput_limit       = local.high ? "perMessageGroupId" : "perQueue"
  message_retention_seconds   = 1209600
  sqs_managed_sse_enabled     = true
  tags                        = var.context.tags
}

resource "aws_sqs_queue" "this" {
  name                        = "${local.name}.fifo"
  fifo_queue                  = true
  content_based_deduplication = var.content_based_deduplication
  deduplication_scope         = local.high ? "messageGroup" : "queue"
  fifo_throughput_limit       = local.high ? "perMessageGroupId" : "perQueue"
  visibility_timeout_seconds  = var.visibility_timeout
  message_retention_seconds   = var.retention_seconds
  receive_wait_time_seconds   = var.receive_wait_seconds
  sqs_managed_sse_enabled     = true
  tags                        = var.context.tags

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.this.arn]
  })
}

resource "aws_sns_topic_subscription" "this" {
  count                = var.subscription == null ? 0 : 1
  topic_arn            = var.subscription.topic_arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.this.arn
  raw_message_delivery = var.subscription.raw

  lifecycle {
    precondition {
      condition     = endswith(var.subscription.topic_arn, ".fifo")
      error_message = "A FIFO queue subscribes to FIFO topics only (topic/v2.1 with fifo = true)."
    }
  }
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
