# Bucket notifications, v1: the event notifications of one bucket, to SNS topics, SQS queues, Lambda
# functions and EventBridge. S3 keeps a single notification configuration per bucket and every write
# replaces all of it, so a bucket has exactly one call of this module, in the stack that owns the bucket;
# two would overwrite each other on every apply.
#
# The destinations must already let S3 deliver: a topic's policy (topic/v2.1, `publishers`), a queue's
# policy, a function's resource policy (lambda-function/v1.0, `invokers`). S3 checks this when the
# configuration is written and refuses it otherwise, so a caller orders this module after them
# (depends_on on the module call). EventBridge needs no permission: S3 sends every event of the bucket
# to the account's default event bus, and rules there decide what happens.

resource "aws_s3_bucket_notification" "this" {
  bucket      = var.bucket
  eventbridge = var.eventbridge

  dynamic "topic" {
    for_each = var.topics
    content {
      id            = topic.key
      topic_arn     = topic.value.arn
      events        = topic.value.events
      filter_prefix = topic.value.prefix
      filter_suffix = topic.value.suffix
    }
  }

  dynamic "queue" {
    for_each = var.queues
    content {
      id            = queue.key
      queue_arn     = queue.value.arn
      events        = queue.value.events
      filter_prefix = queue.value.prefix
      filter_suffix = queue.value.suffix
    }
  }

  dynamic "lambda_function" {
    for_each = var.functions
    content {
      id                  = lambda_function.key
      lambda_function_arn = lambda_function.value.arn
      events              = lambda_function.value.events
      filter_prefix       = lambda_function.value.prefix
      filter_suffix       = lambda_function.value.suffix
    }
  }

  lifecycle {
    precondition {
      condition     = var.eventbridge || length(var.topics) + length(var.queues) + length(var.functions) > 0
      error_message = "A notification configuration with no destination removes the bucket's notifications: remove the module call instead."
    }
  }
}
