# Function, v1: a Lambda function <name_prefix>-<purpose>, its execution role <name_prefix>-<purpose>-exec,
# its log group /aws/lambda/<name_prefix>-<purpose> with a retention, and optionally the SQS queues it
# consumes and the services allowed to invoke it.
#
# The code is a zip in a bucket (`package`): the service's build uploads it, and the stack names the
# object version to run, so a deploy of new code is a change to the stack's settings that a plan shows.
# The module grants the role what the function needs to run (its log stream, the queues it consumes);
# what the function does with the service's data is in `policies`, as for role/v2.0.

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  name      = "${var.context.name_prefix}-${var.purpose}"
  log_group = "/aws/lambda/${local.name}"
  log_arn   = "arn:aws:logs:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:log-group:${local.log_group}"
}

resource "aws_cloudwatch_log_group" "this" {
  name              = local.log_group
  retention_in_days = var.log_retention_days
  tags              = var.context.tags
}

resource "aws_iam_role" "this" {
  name = "${local.name}-exec"
  tags = var.context.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

# What every function needs: write its own log streams, and receive from and delete in the queues it
# consumes (the event source mappings poll with the function's role).
resource "aws_iam_role_policy" "runtime" {
  name = "runtime"
  role = aws_iam_role.this.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${local.log_arn}:*"]
      }],
      length(var.queues) == 0 ? [] : [{
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes"]
        Resource = [for source in values(var.queues) : source.arn]
      }],
      var.dead_letter_arn == null ? [] : [{
        Effect   = "Allow"
        Action   = [startswith(var.dead_letter_arn, "arn:aws:sns:") ? "sns:Publish" : "sqs:SendMessage"]
        Resource = [var.dead_letter_arn]
      }],
    )
  })
}

resource "aws_iam_role_policy" "this" {
  for_each = var.policies
  name     = each.key
  role     = aws_iam_role.this.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [for statement in each.value : {
      Effect   = "Allow"
      Action   = statement.actions
      Resource = statement.resources
    }]
  })
}

resource "aws_lambda_function" "this" {
  function_name                  = local.name
  description                    = var.description
  role                           = aws_iam_role.this.arn
  s3_bucket                      = var.package.bucket
  s3_key                         = var.package.key
  s3_object_version              = var.package.version
  handler                        = var.handler
  runtime                        = var.runtime
  architectures                  = [var.architecture]
  memory_size                    = var.memory_mb
  timeout                        = var.timeout_seconds
  reserved_concurrent_executions = var.reserved_concurrency
  kms_key_arn                    = var.kms_key_arn
  tags                           = var.context.tags

  dynamic "environment" {
    for_each = length(var.environment) == 0 ? [] : [var.environment]
    content {
      variables = environment.value
    }
  }

  dynamic "dead_letter_config" {
    for_each = var.dead_letter_arn == null ? [] : [var.dead_letter_arn]
    content {
      target_arn = dead_letter_config.value
    }
  }

  logging_config {
    log_format = "JSON"
    log_group  = aws_cloudwatch_log_group.this.name
  }

  # The role's policies first: a function created before its role may write logs starts without them.
  depends_on = [aws_iam_role_policy.runtime, aws_iam_role_policy.this]
}

resource "aws_lambda_permission" "this" {
  for_each       = var.invokers
  statement_id   = each.key
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.this.function_name
  principal      = each.value.service
  source_arn     = each.value.source_arn
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_lambda_event_source_mapping" "this" {
  for_each                           = var.queues
  event_source_arn                   = each.value.arn
  function_name                      = aws_lambda_function.this.arn
  batch_size                         = each.value.batch_size
  maximum_batching_window_in_seconds = each.value.batch_window_seconds
  function_response_types            = ["ReportBatchItemFailures"]
  tags                               = var.context.tags

  dynamic "scaling_config" {
    for_each = each.value.max_concurrency == null ? [] : [each.value.max_concurrency]
    content {
      maximum_concurrency = scaling_config.value
    }
  }
}
