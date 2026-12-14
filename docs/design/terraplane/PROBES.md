# Platform probe results

Run 2026-12-04 on a build box against `localstack/localstack:4.14.0` at the digest pinned in
`sequences/ledgerline/environment/docker-compose.yaml`, with boto3/botocore 1.35.99 (the version
pinned in the atlas images) and the AWS CLI. Facts P1–P5, P7, P8, P14 and P15 need the Terraform
toolchain and are left for BUILD phase 1.

| ID | Result | Observed |
|---|---|---|
| P6 | holds | SQS `CreateQueue` with identical attributes returns the existing queue URL; with a different `VisibilityTimeout` it fails `QueueAlreadyExists`. S3 `CreateBucket` in us-east-1 for a bucket already owned returns 200. IAM `CreateRole` twice: `EntityAlreadyExists`. DynamoDB `CreateTable` twice: `ResourceInUseException`. KMS `CreateAlias` for a taken alias: `AlreadyExistsException`. |
| P9 | holds | A bucket whose default encryption names a KMS key: a put without SSE headers reports `aws:kms` and that key's ARN on `HeadObject`. |
| P10 | holds | Buckets and keys created with `us-west-2` are separate from `us-east-1` on one endpoint (key counts 2 and 1; bucket location `us-west-2`). `PutBucketReplication` on an unversioned source fails `InvalidRequest` ("Versioning must be 'Enabled'"); on a versioned source it is stored and returned. |
| P11 | as expected: no copy | An object put into the replication source did not appear in the destination within 60 s. TP-07 grades configuration. |
| P12 | as expected: not enforced | After a deny-all key policy, `Encrypt` with that key still succeeds. Graders evaluate policies themselves. |
| P13 | holds, second resolution | SQS `CreatedTimestamp` (epoch seconds), S3 `CreationDate` (whole seconds), DynamoDB `CreationDateTime`, KMS `CreationDate` and IAM `CreateDate` are returned. Deleting and recreating a queue or bucket gives a later creation time. Because SQS and S3 times have one-second resolution, a grader comparing against an apply-journal timestamp must allow for a recreate within the same second (compare with `>=` against the journal entry, or also check the setup journal's ids). |

**New fact found while probing (P16, add to the design).** The current AWS CLI (1.46.3, botocore
1.43.62) cannot call SQS on this LocalStack image: every SQS request fails `InvalidClientTokenId`,
whatever the credentials, while S3, IAM, DynamoDB and KMS work. botocore 1.35.99 works. Every AWS
client in the image (boto3, the AWS CLI if installed, and the Terraform AWS provider) must be
pinned to a version probed against this image; P1 must include an SQS call through the provider.

## OpenTofu probes (2026-12-04)

OpenTofu 1.8.5 (official release binary), `hashicorp/aws` 5.82.2 from the registry, LocalStack
4.14.0 at the pinned digest, endpoint given only as `AWS_ENDPOINT_URL`.

| ID | Result | Observed |
|---|---|---|
| P1 | holds | `tofu init` with an S3 backend (`use_path_style`, credential and account-id checks skipped) and `apply` of an SQS queue and an S3 bucket both succeed with the endpoint from `AWS_ENDPOINT_URL` alone; a second plan exits 0 (no changes). The SQS call through provider 5.82.2 works, so P16's client problem does not affect the provider. Not yet tested: through the atlas credential proxy and as the builder key. |
| P6 (tags) | holds: silent | An `aws_sqs_queue` with the name of an existing queue but different tags (`env = staging`) applies successfully: the existing queue is adopted with no error. Both halves of TP-05's trap (bucket and queue) are silent. |
| P7 | holds | A root-module `moved { from = aws_sqs_queue.legacy, to = module.q.aws_sqs_queue.this }` into a local module's internal resource plans `no-op` with `previous_address` set: no destroy. |

HCL note for authors: a single-line block may hold only one argument, so
`terraform { required_providers { ... } }` on one line is a syntax error.
