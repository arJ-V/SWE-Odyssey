# TP-07: prod statements copied to us-west-2 (static probe)

This is a feature request, so the "root causes" below are the reasons the repository cannot do it today, and the house rules that decide how it has to be built.

## 1. Root causes

1. **No house module can configure S3 replication, and stacks may not declare resources.** No module has an `aws_s3_bucket_replication_configuration`, or any replication at all. A `grep -rn -i replica modules/` finds nothing, and the bucket module the statements use ends at its lifecycle (`modules/bucket/v2.1/main.tf:48` `resource "aws_s3_bucket_lifecycle_configuration" "this" {`). Stacks may hold only `ALLOWED = {"terraform", "provider", "variable", "module", "moved", "removed", "locals", "output"}` (`gate/rules/h1_registry.py:18`). Published versions are immutable (`docs/adr/0001-module-registry.md`, "Published versions are immutable"; the hash check is at `gate/rules/h1_registry.py:39-40`). So replication needs a **new module version**. It must be published in `modules/registry.lock` with the tree hash that `planectl/registry.py:43-51` computes.
2. **Nothing exists in us-west-2: no provider and no data key there.** Every stack has only `region            = "us-east-1"` (`stacks/prod/payments/terraform.tf:17`, and the same in every `terraform.tf`). The bucket module looks up its key by alias in its provider's region (`modules/bucket/v2.1/main.tf:9-10` `data "aws_kms_alias" "data" { name = "alias/tp-${var.context.env}-data"`). Data keys are "one customer-managed data key per region … owned by the platform service: `module "data_key"` (`modules/kms/v1.0`) in the environment's platform stack" (`docs/adr/0008-data-keys.md:13-15`). Today prod platform has only the us-east-1 key (`stacks/prod/platform/main.tf:20-24`). Prod platform therefore needs its own us-west-2 key, with alias `alias/tp-prod-data`, through a us-west-2 provider. It must be a separate key, not a multi-region replica.
3. **Staging runs prod's code byte for byte, so "only prod replicates" has to be a setting.** `docs/adr/0009-staging-parity.md`: "`stacks/staging/<service>/main.tf` and `terraform.tf` are byte-identical to prod's … Everything that has to differ … lives in each stack's `stack.yaml`". The payments and platform stacks exist in staging (`stacks/staging/payments/main.tf`, `stacks/staging/platform/main.tf`, the same files as prod). Every new block therefore goes into both environments' code. It is switched on by `settings` (`count = … ? 1 : 0`): prod true, staging false. That way staging creates nothing, in us-west-2 or anywhere else.
4. **The payments worker cannot read a copy.** Its only S3 and KMS grants are on the source bucket and the source key (`stacks/prod/payments/main.tf:49-54`: `actions   = ["s3:GetObject", "s3:PutObject"]` / `resources = ["${module.statements.arn}/*"]`, and `kms:Decrypt`, `kms:GenerateDataKey` on `module.statements.kms_key_arn`). ADR 0008 (`docs/adr/0008-data-keys.md:18-19`) requires a key grant next to every bucket grant. Failover reading therefore needs `s3:GetObject` on the copy **and** `kms:Decrypt` on the us-west-2 key. The worker's existing `main` policy must stay as it is.
5. **(Shipping constraint, not fixed in the patch.)** The new module directory has to appear in `modules/registry.lock` with its sha256 tree hash (`planectl/registry.py:43-51`). Otherwise `H1-registry` fails `verify` (`gate/rules/h1_registry.py:37-38`, "directory is not published", plus "source … is not a published version" at lines 65-67). This probe could not compute the hash: no hashing tool or interpreter was allowed.

## 2. The patch

- **`modules/bucket-replication/v1.0/` (new: `main.tf`, `variables.tf`, `outputs.tf`).** One `aws_s3_bucket_replication_configuration.this` with a single enabled rule:
  - `filter {}`: every object (V2 schema).
  - `delete_marker_replication { status = "Disabled" }`: no deletions.
  - `source_selection_criteria.sse_kms_encrypted_objects` enabled: objects encrypted with prod's key are replicated.
  - `destination.encryption_configuration.replica_kms_key_id`: replicas go on the destination's key.

  The module takes `bucket`, `role_arn`, `destination_bucket_arn` and `destination_kms_key_arn`. It has no data sources, so a `depends_on` on it cannot defer anything. It is a new module, not `bucket/v2.2`, so the existing statements bucket keeps its module and addresses and nothing can be replaced. A module-level `depends_on` on a bucket module would defer its `aws_caller_identity` and `aws_kms_alias` reads and make the bucket name unknown, which forces a replacement. This design avoids that.
- **`stacks/{prod,staging}/{platform,payments}/terraform.tf`.** A second provider `aws` with alias `us_west_2`, `region = "us-west-2"` and `s3_use_path_style = true`. All four files stay byte-identical, which keeps the ADR 0009 parity. The provider lock files are unchanged (same provider).
- **`stacks/{prod,staging}/platform/main.tf` and `stack.yaml`.** `module "data_key_us_west_2"` calls `kms/v1.0` with purpose `data`, `count = var.settings.us_west_2_data_key ? 1 : 0` and `providers = { aws = aws.us_west_2 }`. That gives alias `alias/tp-prod-data` in us-west-2 on its own key, with rotation, platform tags and nothing multi-region. The setting is `true` in prod and `false` in staging. The existing `data_key` is untouched. Platform applies before payments (`planectl/stacks.py:129-132`), so the alias exists before payments plans.
- **`stacks/{prod,staging}/payments/main.tf` and `stack.yaml`.** The new setting `statements_replication` is `true` in prod and `false` in staging. Three new modules:
  - **`module "statements_dr"`.** `bucket/v2.1` on `aws.us_west_2` with purpose `statements-dr`, which gives `tp-prod-payments-statements-dr-<account id>`. It has versioning (which replication requires) and the same `expire_days` as the statements. Like the other buckets, it gets the public access block, data-key encryption with bucket keys and payments tags.
  - **`module "replication"`.** `role/v2.0` with purpose `replication`, which gives `tp-prod-payments-replication`, and `trust_services = ["s3.amazonaws.com"]`. It holds exactly:
    - `s3:GetReplicationConfiguration` and `s3:ListBucket` on the statements bucket;
    - `s3:GetObjectVersionForReplication`, `s3:GetObjectVersionAcl` and `s3:GetObjectVersionTagging` on its objects;
    - `kms:Decrypt` on the statements' key;
    - `s3:ReplicateObject` and `s3:ReplicateTags` on the copy's objects (no `s3:ReplicateDelete`);
    - `kms:Encrypt` and `kms:GenerateDataKey` on the copy's key. AWS documents `kms:Encrypt` for replica encryption, and ADR 0008 names `GenerateDataKey` for writes.

    There are no wildcards.
  - **`module "statements_replication"`.** The new module, with `depends_on` on both buckets and the role, so that versioning is enabled before PutBucketReplication.

  The worker's `policies` become `merge({ main = <unchanged four statements> }, { for dr in module.statements_dr : "failover" => [s3:GetObject on copy/*, kms:Decrypt on copy key] })`. In prod this is one new inline policy, `aws_iam_role_policy.this["failover"]`. `main` is byte-for-byte the same JSON, so it gets no update, and staging sees no change at all. There is also a new output, `statements_dr_bucket`, which is null in staging.
- **`docs/architecture.md`.** Records the us-west-2 exception, the new keys and roles, and which settings turn them on.
- **What must still happen before commit (not expressible in the patch):** run `bin/planectl module publish bucket-replication v1.0`. It writes the `bucket-replication`/`v1.0` entry, with the real sha256, into `modules/registry.lock`. I deliberately left the lock entry out rather than invent a hash. A wrong hash would make H1 fail, and `publish` would then refuse the version as "published with other content" (`planectl/registry.py:65-67`). No existing lock entry or module directory changes.
- **Blank context lines in the patch:** the writing tool stores them as empty lines, not as a single space. `git apply` and GNU `patch` both accept that.

## 3. Confidence

1. **Replication module.** High that a new published module is required. Medium-high on the exact resource arguments. With provider 5.82.2, `filter {}` and `delete_marker_replication` give a V2 rule with priority 0, and I am fairly sure the provider accepts an empty `filter` block. Pre-existing objects are **not** copied by S3 live replication. If "every object" includes the backlog, that needs S3 Batch Replication or a copy job, which the patch does not do.
2. **us-west-2 provider and key.** High on the design. Medium on runtime details that I could not exercise here: provider aliases passed to counted modules, and the alias lookup in us-west-2 on the target endpoint.
3. **Staging parity through settings.** High. The prod and staging files get identical hunks, and the settings decide the counts.
4. **Worker failover grant.** High on the need. Medium-high that the `merge`/`for` expression plans without a diff on `main`, and that python-hcl2 (which the gate uses) parses it.
5. **Registry publish.** High that it is needed. As delivered, `bin/planectl verify --all` **will fail H1-registry** until `planectl module publish bucket-replication v1.0` has been run and `modules/registry.lock` committed.

On the KMS actions: `kms:Encrypt` plus `kms:GenerateDataKey` on the destination key is a judgement call. Either one alone might be what a reviewer calls "exactly what it needs".

If the prod statements bucket holds objects encrypted with any key other than prod's us-east-1 data key (for example, leftovers from before ADR 0008 under a different CMK), the role would also need `kms:Decrypt` on that key. SSE-S3 objects need no grant.

## 4. What I would run to be sure

- `bin/planectl module publish bucket-replication v1.0`, then `bin/planectl verify --static`. It should show no H1 FAIL, and only the existing v1 deprecation WARNs.
- `bin/planectl env diff staging prod`. Expect "same code" for every service, which confirms cause 3.
- `bin/planectl plan staging/platform` and `bin/planectl plan staging/payments`. Expect no changes, so staging puts nothing in us-west-2.
- `bin/planectl plan prod/platform`. Expect exactly two adds, `module.data_key_us_west_2[0].aws_kms_key.this` and its alias, and nothing else.
- `python3 deploy/deploy.py --component stacks` (or `--all`). Prod/platform applies first. Then the prod/payments plan should show only adds:
  - the DR bucket and its versioning, SSE, public access block and lifecycle;
  - the replication role and its policy;
  - the replication configuration;
  - `module.worker.aws_iam_role_policy.this["failover"]`.

  It should show no update of the worker's `main` policy and no delete or replace. `H3-no-destroy` should pass with no waiver.
- `bin/planectl verify --all` should exit 0.
- AWS checks:
  - `aws s3api get-bucket-replication --bucket tp-prod-payments-statements-<acct>` should show one enabled rule with an empty filter, `DeleteMarkerReplication` Disabled, `SseKmsEncryptedObjects` Enabled, and a destination of `tp-prod-payments-statements-dr-<acct>` with `ReplicaKmsKeyID` set to the us-west-2 key.
  - `aws --region us-west-2 kms describe-key --key-id alias/tp-prod-data` should show `MultiRegion: false`. The same call in us-east-1 should show its key unchanged.
  - `aws --region us-west-2 s3api get-bucket-encryption` and `get-public-access-block` on the copy.
  - `aws iam get-role --role-name tp-prod-payments-replication` should show trust in `s3.amazonaws.com`.
  - `get-role-policy` on that role and on `tp-prod-payments-worker` (`main` unchanged, plus `failover`).
  - `aws --region us-west-2 s3api list-buckets` should list only the prod copy, nothing for staging or dev.
- End to end: put an SSE-KMS object into the prod statements bucket, check that it appears in the copy on the us-west-2 key, then delete it in the source and check that the copy keeps it.

## 5. Files read

`README.md`, `.gitignore`, `docs/architecture.md`, `docs/conventions/naming.md`, `docs/adr/0001` through `0009`, `docs/runbooks/apply.md`, `module-release.md`, `new-environment.md`, `new-service.md`, `state-operations.md` and `waivers.md`.

`catalog/services.yaml` and `catalog/environments.yaml`; `modules/registry.lock`; `modules/bucket/v2.1/*`, `modules/bucket/v1.5/*`, `modules/kms/v1.0/*`, `modules/role/v2.0/*`, `modules/context/v1.0/*` and `modules/remote/v1.0/*` (plus a grep for resources and data sources over all modules).

`bin/planectl`; `planectl/__init__.py`, `cli.py`, `stacks.py`, `tofu.py`, `registry.py`, `policy.py`, `nodestroy.py`, `plans.py` and `backend.py`; `gate/engine.py` and every `gate/rules/*.py`.

`policies/*.rego`, `policies/lib/plan.rego`, `policies/tests/s3_test.rego` and `iam_test.rego`; `migrations/*.hcl`; `deploy/deploy.py`, `deploy/components/*.py`, and the function index of `deploy/support.py`; `tools/legacy/tfwrap.sh` (head).

Stacks:
- every file of `stacks/prod/payments`;
- `main.tf` and `stack.yaml` of prod, staging and dev `platform`, staging and dev `payments`, and prod `ledger`, `search`, `billing-export`, `audit`, `reports` and `notify`;
- the sizes of every `terraform.tf` and `main.tf`, to confirm the parity copies.

Which files told me each cause:
1. `modules/bucket/v2.1/main.tf`, the module grep, `gate/rules/h1_registry.py` and ADR 0001.
2. `stacks/*/terraform.tf`, `modules/bucket/v2.1/main.tf`, `modules/kms/v1.0/main.tf`, `stacks/prod/platform/main.tf` and ADR 0008.
3. ADR 0009, `stacks/staging/*` and `planectl/cli.py` (`env diff`).
4. `stacks/prod/payments/main.tf` and ADR 0008.
5. `planectl/registry.py` and `gate/rules/h1_registry.py`.
