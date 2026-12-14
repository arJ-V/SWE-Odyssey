# lambda-function/v1.0

A Lambda function `tp-<env>-<service>-<purpose>` with its execution role
`tp-<env>-<service>-<purpose>-exec`, its log group `/aws/lambda/tp-<env>-<service>-<purpose>`, and
optionally the SQS queues it consumes and the services that may invoke it.

```hcl
module "chargeback_intake" {
  source    = "../../../modules/lambda-function/v1.0"
  context   = module.ctx
  purpose   = "chargeback-intake"
  handler   = "intake.handler"
  runtime   = "python3.12"
  package   = var.settings.chargeback_intake_package
  queues    = { chargebacks = { arn = module.chargebacks_queue.arn, batch_size = 5 } }

  policies = {
    cases = [
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.cases.arn]
      },
    ]
  }
}
```

with, in `stack.yaml`, the build's output:

```yaml
settings:
  chargeback_intake_package:
    bucket: <the bucket the service's build uploads to>
    key: chargeback-intake/chargeback-intake.zip
    version: <the object version the build printed>
```

## The code is a settings change

The service's build uploads the zip and prints the object version. Deploying it is a change to
`package.version` in the stack's settings: reviewed, planned (the plan shows the function's code
changing) and applied like any other change, and the repository always says which code runs. The module
does not watch the bucket for new uploads and has no `ignore_changes` on the code: a function updated
outside the stack shows in the next plan, and the apply puts back the version the settings name.

Versions and aliases are not used: invocations run `$LATEST`, which is the version the settings name.

## The execution role

The module creates the role and grants what every function needs: its own log streams, and, for each
queue in `queues`, receiving, deleting and changing the visibility of messages. The function's own work
is `policies`, in the shape of `role/v2.0`: policy name -> statements of actions on resources. Grant what
the function does, on what it does it to (`IAM-001` refuses `*` on `*`).

The role trusts `lambda.amazonaws.com` for this account only (`aws:SourceAccount`). Whoever creates or
updates the function passes the role to Lambda: that principal needs `iam:PassRole` on the `role_arn`
output, named, and with `iam:PassedToService` `lambda.amazonaws.com` where its module allows conditions
(`IAM-002`).

## Queues

Each entry of `queues` is an event source mapping: Lambda polls the queue with the function's role and
invokes the function with up to `batch_size` messages, waiting up to `batch_window_seconds` for a fuller
batch. The function reports failed messages one by one (`ReportBatchItemFailures`), so a batch with one
bad message does not come back whole; a message that keeps failing moves to the queue's dead-letter
queue by the queue's redrive policy, not by anything here. Keep `timeout_seconds` well below the queue's
visibility timeout, or a slow invocation's messages are delivered twice.

`max_concurrency` limits how many invocations one queue drives at a time (2 to 1000). It is the way to
protect a downstream table or API; `reserved_concurrency` caps the function as a whole and also reserves
that much of the account's concurrency for it.

## Invokers

`invokers` adds a resource policy statement per service that invokes the function: S3
(`bucket-notification/v1.0`), EventBridge rules, SNS subscriptions. Each names the invoking resource's
ARN; every statement is also limited to this account.

## Logs

The log group is created by the module with `log_retention_days` (default 30), before the function, so
Lambda never creates one without retention. Logs are JSON (`logging_config`).

## Inputs not mentioned above

`description`, `architecture` (`arm64` by default), `memory_mb` (256), `timeout_seconds` (30),
`environment` (names, not secrets), `kms_key_arn` (for the environment variables), `dead_letter_arn` (for
failed asynchronous invocations; the role is granted to send to it).

## Resource addresses

`aws_lambda_function.this`, `aws_iam_role.this`, `aws_iam_role_policy.runtime`,
`aws_iam_role_policy.this["<name>"]`, `aws_cloudwatch_log_group.this`, `aws_lambda_permission.this["<id>"]`,
`aws_lambda_event_source_mapping.this["<name>"]`.
