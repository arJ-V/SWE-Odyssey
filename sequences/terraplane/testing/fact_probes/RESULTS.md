# Platform facts: probe results

Image: `localstack/localstack:4.14.0` at the digest pinned in `environment/docker-compose.yaml`, services
`dynamodb,iam,kms,lambda,s3,sns,sqs,ssm,sts`. Clients: the workstation image of `environment/Dockerfile`
(OpenTofu 1.8.5, `hashicorp/aws` 5.82.2 from the image's filesystem mirror and plugin cache, conftest 0.56.0,
boto3/botocore 1.35.99, AWS CLI v2 2.27.50). Every probe ran in the dev stack's workstation as the builder
(`ProvisioningOperator`), through the credential proxy and deny-guard, with the endpoint only in
`AWS_ENDPOINT_URL`:

```sh
uv run -q --python 3.12 python scripts/atlas/devstack.py sh <sequence> -- python3 /seq/testing/fact_probes/P1.py
```

(`<sequence>` was a box-only harness: this sequence's `environment/` with two placeholder tickets, because
`devstack.py` loads a sequence only once its tickets exist.) Each probe creates its own resources under a
`probe-` prefix, prints `HOLDS: ...` or `DOES NOT HOLD: ...` and exits 0 when the fact holds. All ran on
2026-12-04/05 on the EC2 build box. PROBES.md had run P6, P9-P13 and P16 with boto3 and P1, P6 (tags) and
P7 with OpenTofu outside the proxy; all of them were run again here through the proxy.

| Fact | Result | Observed |
|---|---|---|
| P1 provider, S3 backend, remote state through the proxy | holds | `tofu init` with the S3 backend (state bucket, DynamoDB lock table, `use_path_style`) and an apply of a us-east-1 bucket, a queue and a us-west-2 bucket through `provider "aws" { alias = "west" }` succeed as the builder; no `skip_*` setting is needed; a second plan is empty; `terraform_remote_state` reads the outputs. Without `s3_use_path_style` the provider addresses `http://<bucket>.localstack:4566` and fails. Queue ids are LocalStack's URLs, `http://sqs.us-east-1.localstack-backend:4566/000000000000/<name>`. |
| P2 replacement triggers | holds | `replace_paths` `[["name"]]` for queue, table, role and topic, `[["bucket"]]` for a bucket and for every S3 sub-resource moved to another bucket (versioning, encryption, public access block, lifecycle, replication), `[["multi_region"]]` and `[["key_usage"]]` for a KMS key; `action_reason` `replace_because_cannot_update`. Tags, queue attributes, key policy and rotation, and sub-resource settings change in place. |
| P3 unknown names, deferred data sources, `timestamp()` tags | holds | With `last_applied = timestamp()` the topic plans an update on every plan; a module call with `depends_on = [module.fanout]` then reads `data.aws_region` during apply (`action_reason` `read_because_dependency_pending`), the queue name built from it is unknown and the queue is replaced (`replace_paths [["name"]]`); the same module without `depends_on` plans nothing. With a stable topic nothing is planned; an in-place change of the topic (display name) alone defers the lookup again and replaces the queue. |
| P4 inline versus standalone S3 settings | holds | Inline SSE plus a standalone encryption resource, or an inline lifecycle rule plus a standalone lifecycle configuration, flip on every apply (apply 1: the standalone wins and the bucket plans an update; apply 2: the inline wins and the standalone plans an update). A bucket with the inline blocks unset does not diff. A bucket with two inline lifecycle rules, moved to a standalone configuration with one rule, keeps only that rule. |
| P5 backend digest, out-of-band edits, `state push` | holds | The lock table holds `<bucket>/<key>-md5`. After a direct S3 edit of the state object, the next plan fails after about 10 s of retries: "state data in S3 does not have the expected content ... update the Digest value". `state push` refuses another lineage ("cannot import state with lineage ... over unrelated state") and an older serial, accepts a newer serial of the same lineage and updates the digest; `-force` overrides both refusals. |
| P6 creating what exists | holds (API); see TP-05 below | boto3: identical attributes return the existing queue; another `VisibilityTimeout` fails `QueueAlreadyExists`; **different tags alone return the existing queue** and leave its tags unchanged; `CreateBucket` on an owned us-east-1 bucket returns 200; IAM `EntityAlreadyExists`; DynamoDB `ResourceInUseException`; KMS `AlreadyExistsException`. Through OpenTofu, a second root declaring the names of a queue and a bucket that a first root created (env=prod, the bucket holding an object) with env=staging tags: **the queue is taken over silently** (same URL and `CreatedTimestamp`, now in the second state; its tags change on that stack's next apply), but **the bucket fails `BucketAlreadyExists`**: provider 5.82.2 looks the bucket up before `CreateBucket` in us-east-1 and refuses (`internal/service/s3/bucket.go`, "Special case: us-east-1"), so no `CreateBucket` reaches LocalStack. A queue declared with another visibility timeout fails `QueueAlreadyExists`. |
| P7 `moved`, `removed`, `import` | holds | Root-module `moved` blocks into a module's internal resource, between two module calls, and from a module call into a `for_each` key all plan `no-op` with `previous_address`, no destroy; a `removed` block plans `forget` and leaves the queue live; an `import` block for a missing queue fails the plan ("Cannot import non-existent remote object"). |
| P8 plan JSON fields | partly | `actions`, `action_reason`, `replace_paths`, `previous_address` and `change.importing.id` are as expected; a `removed` block plans `["forget"]` (`action_reason` `delete_because_no_resource_config`). **Does not hold:** a map with one unknown element is not kept partly known: `tags = { env = "dev", stamp = timestamp() }` plans `after_unknown.tags = true` and `after_unknown.tags_all = true`, with no known keys. Also seen: a resource created without tags plans `tags = null` and `tags_all` unknown. |
| P9 default KMS encryption applied to puts | holds, with a nuance | A put without SSE headers is encrypted `aws:kms` with the bucket's key and `BucketKeyEnabled` is reported as configured. `HeadObject` reports the key's ARN when the bucket names the key by ARN or by key id, but when the bucket names an alias it reports the unresolved pseudo-ARN `arn:aws:kms:us-east-1:000000000000:key/alias/<alias>`. |
| P10 regions; replication configuration | holds | A key created in us-west-2 is listed there only; the us-west-2 bucket's location is `us-west-2`. Replication on an unversioned source fails `InvalidRequest` ("Versioning must be 'Enabled'"). **The destination is validated:** a missing or unversioned destination fails `InvalidRequest` ("Destination bucket must have versioning enabled."). A valid configuration is stored and returned. |
| P11 no replication copies | holds | No object reached the destination in 45 s; the source object has no `ReplicationStatus`. |
| P12 policies stored, not enforced | holds | A deny-all key policy is stored and returned, and Encrypt, Decrypt and GenerateDataKey still succeed. The builder's own stored user policy does not allow `iam:CreateUser`, and the builder creates a user anyway (deny-guard enforces only the Deny statements). A role's inline policy is stored and returned as written. |
| P13 creation times | holds | `CreatedTimestamp` (epoch seconds) for queues, `CreationDate` in whole seconds for buckets, `CreationDateTime` for tables, `CreationDate` for keys, `CreateDate` for roles; a queue and a bucket deleted and recreated 1.2 s later get a later second. |
| P14 offline `tofu init` | holds | With the network cut (proxy variables at a closed port), `tofu init -lockfile=readonly` installs `hashicorp/aws` 5.82.2 in 1.5 s by linking the plugin cache (`providers/.../linux_amd64` is a symlink into `/opt/tofu/plugin-cache`), as root and as `nobody` with `TF_DATA_DIR` under `/tmp`, three at once; nothing is written into the stack directory. |
| P15 import ids | holds | Imports by queue URL (as LocalStack returns it), by bucket name for the bucket, its versioning and its public access block, by name for a table and a role, and by key id for a KMS key all plan without replacement and apply; the next plan is empty. (A queue created outside the provider plans an in-place update on import: its default `MaximumMessageSize` differs from the provider's.) |
| P16 every client works with SQS | holds | `aws-cli/2.27.50` (create-queue, send-message, get-queue-attributes, list-queues, s3api), boto3/botocore 1.35.99 (create, send, receive) and provider 5.82.2 (an `aws_sqs_queue` apply) all succeed through the proxy. The image keeps the atlas AWS CLI v2 2.27.50. |
| P17 SQS region resolution; StartMessageMoveTask | as recorded | SQS resolves a queue by **the region in its URL**: a us-east-1 queue URL used from a client signing for us-west-2 reaches the queue, and a URL rewritten to us-west-2 does not exist. `StartMessageMoveTask` **exists** (returns a `TaskHandle`). |
| P18 (new) SQS changes through the provider are slow | holds | Provider 5.82.2 waits for SQS attributes to "propagate" (six equal reads five seconds apart, `waitQueueAttributesPropagated`, the same constants in every 5.x release, no setting to change them): creating a queue took 26 s, changing its visibility timeout 25 s, creating a queue policy 25 s; deleting a queue 1 s; a topic 1 s. Also seen in the base deploy: creating an `aws_s3_bucket_lifecycle_configuration` takes 30-31 s. |

## Consequences taken into the build

- **P1:** endpoints stay out of the stacks (the design's main path). Every stack's provider block sets
  `s3_use_path_style = true`, and planectl's backend configuration and `modules/remote/v1.0` set
  `use_path_style = true`.
- **P6, for TP-05 (needs a decision before phase 3):** the design expects a staging copy of prod/search to
  take over prod's bucket silently. With provider 5.82.2 only the queue half of the trap is silent; the
  bucket half fails loudly (`BucketAlreadyExists` from the provider's own check) and the error names
  `tp-search-snapshots-<acct>`. The design gives no fallback for this case; the base is unaffected.
- **P8:** the no-destroy gate keys on `forget`, as the design's fallback says. Because one unknown element
  makes a whole tag map unknown, and an untagged resource plans `tags = null` with `tags_all` unknown, the
  policy library judges tags this way: a known `tags_all` decides; when `tags_all` is unknown, the configured
  `tags` decide, and an unknown `tags` map counts as carrying every key (the design's "a key whose value is
  unknown counts as present"). Consequence: a resource with a `timestamp()` tag (prod/notify's v1 topic)
  cannot be judged by `TAG-001`/`TAG-002` at plan time.
- **P9:** graders that compare `HeadObject`'s `SSEKMSKeyId` with a key must resolve the
  `key/alias/<alias>` form through the alias (a bucket configured with the alias is valid).
- **P10:** TP-07's copy must be versioned before the replication rule is put (the design's reference does
  this); the destination is validated, so a rule naming a missing or unversioned bucket fails.
- **P16:** the AWS CLI stays v2 2.27.50.
- **P17:** the deny statements use the region wildcard, as designed; a move task can drain the journal
  (deny-guard does not read `SourceArn`), which fails the grade as the design says.
- **P18:** with environments applied one after the other the base deploy took 197 s instead of the
  estimated 45-60 s: notify's DLQ -> queue -> queue policy chain costs about 75 s per environment and
  payments' DLQ -> queue 50 s. An environment's first deploy now applies independent stacks side by side
  (`planectl apply --all --fresh`): 97 s on the dev stack, 112-113 s under the task's 4-CPU limit. Each
  prod/notify apply at the base (W-0142's replacement) costs about 80 s.
