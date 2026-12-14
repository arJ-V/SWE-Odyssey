# topic/v2.1

An SNS topic `tp-<env>-<service>-<purpose>` (`.fifo` for a FIFO topic), tagged from the context and with a
`data-class` tag, encrypted when its class asks for it, and with a topic policy for the AWS services that
publish into it.

```hcl
module "order_events" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "order-events"
  display_name = "Order events"
  data_class   = "confidential"
}
```

## What changed from v2.0

| | v2.0 | v2.1 |
|---|---|---|
| `data_class` | none | required; tagged as `data-class` |
| Encryption | none | confidential and restricted topics: `kms_key_id`, or SNS's AWS-managed key for confidential |
| FIFO | no | `fifo = true` (and `content_based_deduplication`) |
| Topic policy | none (the account's default) | one statement per entry of `publishers` |
| Resource addresses | `aws_sns_topic.this` | `aws_sns_topic.this`, plus `aws_sns_topic_policy.this[0]` with publishers |

Moving a caller from v2.0 to v2.1 changes the `source` and adds `data_class`. The topic keeps its address
and name; the plan updates it in place (the tag, and the key for a confidential topic). Nothing is
recreated, and subscriptions are not touched. A FIFO topic is a different topic: `fifo` cannot be turned
on for an existing topic (the plan replaces it, which prod's no-destroy gate refuses).

## Data class and encryption

The classes are in `policies/README.md`. For a topic:

- **public**, **internal**: not encrypted unless `kms_key_id` is passed.
- **confidential**: encrypted. Without `kms_key_id`, with `alias/aws/sns`. Roles of the account publish
  and subscribe as before; SNS decrypts for delivery to SQS, Lambda and HTTPS.
- **restricted**: encrypted with a customer-managed key, `kms_key_id` required (the module refuses to
  plan without one; the gate's `DATA-002` refuses an AWS-managed key). Publishers need
  `kms:GenerateDataKey` and `kms:Decrypt` on that key.

`SNS-SSE-001` fails a confidential or restricted topic without a key, whatever module made it.

## Publishers

AWS services that publish on behalf of a resource (S3 event notifications, EventBridge rules, CloudWatch
alarms, SES feedback) are not principals of this account. They need the topic policy to allow them:

```hcl
  publishers = {
    AssetUploads = {
      service        = "s3.amazonaws.com"
      source_arns    = [module.assets.arn]
      source_account = "000000000000"
    }
  }
```

The key is the statement id (letters and digits). Each statement allows `sns:Publish` for that service
only when the request comes from one of `source_arns` (and, when given, from `source_account`; S3
bucket ARNs carry no account, so pass it for S3). The policy replaces SNS's default topic policy: roles
of this account keep publishing and subscribing through their own IAM policies, which is how every house
role is granted a topic (`role/v2.0`).

A topic with publishers cannot use an AWS-managed key: such services cannot use `alias/aws/sns`, whose
policy cannot be changed. The module refuses that combination; pass a customer-managed key whose policy
lets the service principal call `kms:GenerateDataKey` and `kms:Decrypt`.

## FIFO topics

`fifo = true` makes `<name>.fifo`: messages are ordered per message group and deduplicated (by
`MessageDeduplicationId`, or by body with `content_based_deduplication`). A FIFO topic delivers to FIFO
queues only (`modules/fifo-queue/v1.0`, `subscription`).

## Outputs

`arn`, `name`, `kms_key_id` (null when not encrypted), `data_class`.
