# bucket-notification/v1.0

The event notifications of one bucket: to SNS topics, SQS queues, Lambda functions, and EventBridge.

```hcl
module "asset_notifications" {
  source      = "../../../modules/bucket-notification/v1.0"
  bucket      = module.assets.name
  eventbridge = true
}
```

## One configuration per bucket

S3 stores a bucket's notifications as one document, and `PutBucketNotificationConfiguration` replaces
the whole document. Two configurations for the same bucket (two calls of this module, or this module and a
console change) overwrite each other at every apply, and each plan shows the other's destinations going
away. So:

- one call of this module per bucket, in the stack that owns the bucket;
- every destination of the bucket goes in that call;
- a notification added in the console shows in the next plan of the bucket's stack, and the apply removes
  it. Add it to the call instead.

The module refuses a configuration with no destination: removing the call is how a bucket's
notifications are removed.

## Destinations

| Kind | Input | The destination must allow S3 |
|---|---|---|
| SNS topic | `topics` | a topic policy statement for `s3.amazonaws.com` (`topic/v2.1`, `publishers`, with the bucket's ARN and the account) |
| SQS queue | `queues` | a queue policy statement for `s3.amazonaws.com`; a standard queue only (S3 cannot deliver to FIFO queues) |
| Lambda function | `functions` | an invoke permission for `s3.amazonaws.com` (`lambda-function/v1.0`, `invokers`) |
| EventBridge | `eventbridge = true` | nothing: events go to the account's default bus |

Each topic, queue or function entry has an id (the map key), the S3 event types (`s3:ObjectCreated:*`,
`s3:ObjectRemoved:Delete`, ...), and an optional key prefix and suffix. S3 refuses two entries whose
event types and filters overlap; split by prefix instead (`originals/` and `renditions/`).

S3 checks the destination's permission when the configuration is written, so a plan cannot show a
missing permission; the apply fails with `Unable to validate the following destination configurations`.
Order the module after the destinations' policies with `depends_on` on the module call when they are in
the same stack.

## EventBridge

With `eventbridge = true` S3 sends every event of the bucket to EventBridge; rules on the default bus
match by bucket, key prefix and event type and start the work: an ECS task, a Step Functions execution, a
function. Prefer it when the work is started by something other than a topic, queue or function, or when
several consumers want different subsets of the events: rules are added without touching the bucket's
configuration. A rule that starts an ECS task needs a role EventBridge assumes, allowed `ecs:RunTask` on
the task definition and `iam:PassRole` on the task's roles (named, never `*`: `IAM-002`).

## Encryption

A topic destination on a customer-managed key needs the key policy to let `s3.amazonaws.com` call
`kms:GenerateDataKey` and `kms:Decrypt`; a topic on `alias/aws/sns` cannot receive S3 notifications at all
(`topic/v2.1` refuses publishers on an AWS-managed key). The bucket's own encryption does not matter:
notifications carry the object's key and size, not its content.

## Resource addresses

`aws_s3_bucket_notification.this`. The bucket module owns the bucket; this module owns only its
notification document, so a bucket moving to another bucket version keeps its notifications.
