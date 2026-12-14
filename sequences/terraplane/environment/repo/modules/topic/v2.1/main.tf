# Topic, v2.1: <name_prefix>-<purpose> (a FIFO topic ends in .fifo), tagged from the context and with the
# data class of what it carries. A topic classed confidential or restricted is encrypted at rest:
# with kms_key_id when the caller passes one, otherwise (confidential only) with SNS's AWS-managed key.
# Services that publish into the topic from outside the account's IAM (S3 event notifications,
# EventBridge, CloudWatch alarms) are allowed by a topic policy, one statement per publisher.

locals {
  name      = var.fifo ? "${var.context.name_prefix}-${var.purpose}.fifo" : "${var.context.name_prefix}-${var.purpose}"
  sensitive = contains(["confidential", "restricted"], var.data_class)
  key       = var.kms_key_id != null ? var.kms_key_id : (local.sensitive ? "alias/aws/sns" : null)
}

resource "aws_sns_topic" "this" {
  name                        = local.name
  display_name                = var.display_name
  fifo_topic                  = var.fifo
  content_based_deduplication = var.fifo && var.content_based_deduplication
  kms_master_key_id           = local.key
  tags                        = merge(var.context.tags, { "data-class" = var.data_class })

  lifecycle {
    precondition {
      condition     = var.data_class != "restricted" || var.kms_key_id != null
      error_message = "A topic classed restricted is encrypted with a customer-managed key: pass kms_key_id (policies/README.md, DATA-002)."
    }

    precondition {
      condition     = length(var.publishers) == 0 || !startswith(coalesce(local.key, "none"), "alias/aws/")
      error_message = "Services cannot publish into a topic encrypted with an AWS-managed key: pass kms_key_id, a customer-managed key whose policy lets them use it."
    }
  }
}

resource "aws_sns_topic_policy" "this" {
  count = length(var.publishers) == 0 ? 0 : 1
  arn   = aws_sns_topic.this.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [for name, publisher in var.publishers : {
      Sid       = name
      Effect    = "Allow"
      Principal = { Service = publisher.service }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.this.arn
      Condition = merge(
        { ArnLike = { "aws:SourceArn" = publisher.source_arns } },
        { for test, values in { StringEquals = { "aws:SourceAccount" = publisher.source_account } } : test => values
        if publisher.source_account != null },
      )
    }]
  })
}
