# TP-07: prod statements copied to us-west-2

This request asks for a new feature, so the "root causes" below are the gaps in the current tree that stop it from doing what the request asks. Each one is something the patch has to supply.

**Read this first: the patch cannot pass `verify` as it stands.** It adds a new house module, `modules/replication/v1.0`, and the gate requires every module directory to have an entry in `modules/registry.lock` with the sha256 of its files (`planectl/registry.py:43-51`, `gate/rules/h1_registry.py:36-40`). I could not compute that hash under the read-only rules: no `shasum`, no interpreters, no running `planectl`. Writing a made-up hash would fail the same check, so I left the lock entry out. Before verify or deploy, run one step that writes it:

```
bin/planectl module publish replication v1.0
```

Without that step, `verify` reports H1-registry FAILs: "modules/replication/v1.0: directory is not published" and, at each `module "statements_replication"` call, "source ... is not a published version". Everything else in the patch is complete.

## 1. Root causes

1. **Nothing in the repository can create an S3 replication configuration, and the published modules may not be changed.**
   - Stacks may only call published modules: "Stacks declare no resources and no data sources of their own" (`docs/adr/0001-module-registry.md:13`). The gate enforces this at `gate/rules/h1_registry.py:18` (`ALLOWED = {"terraform", "provider", "variable", "module", "moved", "removed", "locals", "output"}`).
   - No module under `modules/` has an `aws_s3_bucket_replication_configuration`. `modules/bucket/v2.1/main.tf:13-76` only manages the bucket, versioning, SSE, the public access block and the lifecycle.
   - "Published versions are immutable" (`docs/adr/0001-module-registry.md:19`), and the request says no published module version may change.
   - So a new module version is needed: `modules/replication/v1.0`.

2. **Prod has no data key in us-west-2.** The DR bucket would encrypt with that key, but only us-east-1 has one.
   - `modules/bucket/v2.1/main.tf:9-11` looks the key up by alias in the provider's region: `data "aws_kms_alias" "data" { name = "alias/tp-${var.context.env}-data" }`.
   - The only data key is the us-east-1 one: `stacks/prod/platform/main.tf:20-24` (`module "data_key"`). Every provider is pinned to us-east-1: `stacks/prod/platform/terraform.tf:17` (`region            = "us-east-1"`).
   - ADR 0008 says "one customer-managed data key per region, alias `alias/tp-<env>-data` … in the environment's platform stack" (`docs/adr/0008-data-keys.md:13-15`). Bucket modules "find the key by its alias in their provider's region" (line 16), and "Platform stacks apply first … so the alias exists before any bucket stack plans" (lines 17-18).
   - The request forbids making the existing key multi-region, and forbids replacing it. So the fix is a separate key, created with the existing `kms/v1.0` module on a us-west-2 provider.

3. **The prod payments stack has no us-west-2 provider, no DR bucket, no replication role and no replication configuration.** See `stacks/prod/payments/main.tf:1-70` and `stacks/prod/payments/terraform.tf:16-19`.
   - Replicating "every object, those encrypted with prod's key included" needs two things in the configuration: `source_selection_criteria.sse_kms_encrypted_objects = Enabled` and a `replica_kms_key_id`.
   - The role also needs `kms:Decrypt` on prod's key. The statements bucket is SSE-KMS with that key (`modules/bucket/v2.1/main.tf:28-38`).
   - "No deletions" means `delete_marker_replication = Disabled` and no `s3:ReplicateDelete` on the role.

4. **The worker cannot read the copy, and the copy is on a different key.**
   - The worker's grants cover only the us-east-1 bucket and key: `stacks/prod/payments/main.tf:49-54` (`resources = ["${module.statements.arn}/*"]`, then `resources = [module.statements.kms_key_arn]`).
   - ADR 0008 requires "kms:Decrypt to read objects, kms:GenerateDataKey to write them, whatever grants it the bucket" (`docs/adr/0008-data-keys.md:19-21`). It also says "nothing on our platform fails without it" (line 26).

5. **Staging runs prod's code byte for byte, but must neither replicate nor touch us-west-2.**
   - "`stacks/staging/<service>/main.tf` and `terraform.tf` are byte-identical to prod's … Everything that has to differ … lives in each stack's `stack.yaml`" (`docs/adr/0009-staging-parity.md:13-16`). Staging's payments and platform files are identical to prod's today.
   - So the DR pieces, including the provider region, have to be switched on by a setting (`dr_region`) that only prod's `stack.yaml` sets. Adding them as unconditional prod-only code would break parity.

## 2. The patch

- **`modules/replication/v1.0/{main,variables,outputs}.tf` (new):** one `aws_s3_bucket_replication_configuration.this` with a single rule `all-objects`:
  - `status = Enabled`, with an empty `filter {}` so the whole bucket replicates.
  - `delete_marker_replication { status = "Disabled" }`.
  - `source_selection_criteria { sse_kms_encrypted_objects { status = "Enabled" } }`.
  - A destination bucket ARN with `encryption_configuration { replica_kms_key_id = <destination data key> }`.
  - Inputs: `bucket`, `role_arn`, `destination_bucket_arn`, `replica_kms_key_arn`. It names and tags nothing (the resource takes no tags).
  - Its lock entry has to be written with `bin/planectl module publish replication v1.0`, as described at the top.
- **`stacks/{prod,staging}/platform/terraform.tf` and `stacks/{prod,staging}/payments/terraform.tf` (identical edits):**
  - Add `provider "aws" { alias = "dr"; region = try(var.settings.dr_region, "us-east-1"); s3_use_path_style = true }`.
  - In staging the provider points at the home region and nothing uses it.
  - The lock files are unchanged (same provider).
- **`stacks/{prod,staging}/platform/main.tf` (identical):**
  - Add `module "data_key_dr"`: `kms/v1.0` with `providers = { aws = aws.dr }`, `purpose = "data"`, and a count of 1 only when `dr_region` is set. It creates a new single-region key with alias `alias/tp-prod-data` in us-west-2.
  - `module.data_key` is untouched, so nothing is replaced.
  - Add output `dr_data_key_arn`.
- **`stacks/prod/platform/stack.yaml`:** `settings: { dr_region: us-west-2 }`.
- **`stacks/{prod,staging}/payments/main.tf` (identical):**
  - `locals.statements_dr` is true only when `dr_region` is set.
  - **`module "statements_dr"`** uses `bucket/v2.1` on `aws.dr` with purpose `statements-dr`. That gives `tp-prod-payments-statements-dr-<account id>`, tagged and named from the payments context, with versioning on (replication needs it). It finds `alias/tp-prod-data` in us-west-2 by itself. Its public access block and lifecycle match the other statements bucket (`expire_days = var.settings.statements_expire_days`).
  - **`module "replication"`** uses `role/v2.0` with purpose `replication`, giving `tp-prod-payments-replication`, trusted by `s3.amazonaws.com`. Its one inline policy grants:
    - `s3:GetReplicationConfiguration` and `s3:ListBucket` on the source bucket;
    - `s3:GetObjectVersionForReplication`, `s3:GetObjectVersionAcl` and `s3:GetObjectVersionTagging` on `source/*`;
    - `kms:Decrypt` on prod's us-east-1 key;
    - `s3:ReplicateObject` and `s3:ReplicateTags` on `dr/*`;
    - `kms:Encrypt` and `kms:GenerateDataKey` on the us-west-2 key.
    - It has no `s3:ReplicateDelete` and no wildcards.
  - **`module "statements_replication"`** uses `replication/v1.0` on the existing source bucket, with `depends_on` on both buckets and the role, so versioning and the policy exist first.
  - **Worker:** `policies` becomes `merge({ main = <unchanged> }, { for copy in module.statements_dr : "failover" => [...] })`. That adds an inline policy `failover` with `s3:GetObject` on `dr/*` and `kms:Decrypt` on the us-west-2 key. The `main` policy produces the same JSON as before, so its other access does not change. In staging the map has no `failover` key.
  - Output `statements_dr_bucket`.
  - All references to counted modules go through `for` expressions or `one([...])`, so a count of 0 (staging) is never indexed.
- **`stacks/prod/payments/stack.yaml`:** `dr_region: us-west-2`. Staging's `stack.yaml` files are untouched, so staging creates nothing new and nothing in us-west-2.
- **`docs/architecture.md`:** records the us-west-2 exception, payments' DR copy and the new module.

**Expected prod plans:** only creates.
- Platform: one key and one alias in us-west-2.
- Payments: the DR bucket and its sub-resources, the role and its policy, the replication configuration, and `aws_iam_role_policy.this["failover"]` on the worker.

There are no deletes or replacements, so no waiver is needed. Platform applies before payments (`planectl/stacks.py:130-132`), so the us-west-2 alias exists before the DR bucket's data source reads it.

## 3. Confidence

1. **New replication module needed: high.** The ADR and the gate are explicit. However, the patch is **incomplete without the publish step**, because I could not produce the sha256 read-only.
2. **us-west-2 data key in the platform stack via `kms/v1.0` on an aliased provider: high.** ADR 0008 and the bucket module's alias lookup leave no other reading. The key is not multi-region and the existing key is untouched.
3. **Payments DR bucket, role and replication rule: medium-high.**
   - The design is right. Exact IAM action sets are judgment calls: I added `kms:GenerateDataKey` next to `kms:Encrypt` because ADR 0008 maps writes to `GenerateDataKey` and the destination uses bucket keys.
   - Mirroring `expire_days` on the copy is also a judgment call; drop that line if Finance wants the copy kept forever.
   - LocalStack's round-trip of the replication configuration (a possible perpetual diff on `filter`/`priority`) is unverified.
   - Existing objects: S3 live replication only copies objects written after it is enabled. If "every object" must include today's backlog, that needs S3 Batch Replication or a one-off copy, which this patch does not include.
4. **Worker failover grant: high.**
5. **Settings-gated, byte-identical staging code: high** for parity. Medium that python-hcl2, the gate's parser, accepts the multi-line `for` expression inside `merge(...)`. It should, but I have not run it.

## 4. What I would run to be sure

- `bin/planectl module publish replication v1.0`, then `bin/planectl verify --static`. Expect 0 FAILs: H1 confirms the module is published and the stacks parse, H4 is fine, and the only WARNs are the existing deprecated v1 calls.
- `bin/planectl env diff staging prod`. Expect payments and platform to report "same code".
- `bin/planectl plan prod/platform`. Expect only `module.data_key_dr[0].aws_kms_key.this` and `.aws_kms_alias.this` to be created, with no change to `module.data_key`.
- `bin/planectl plan staging/platform` and `bin/planectl plan staging/payments`. Expect no changes.
- `python3 deploy/deploy.py --component stacks`, then `bin/planectl plan prod/payments`. Expect only creates (the DR bucket set, `module.replication[0]`, `module.statements_replication[0]`, the worker's `failover` policy) and no H3 or policy findings. A second plan after the apply should show no changes.
- `bin/planectl verify --all`. Expect 0 findings.
- Live checks:
  - `aws s3api get-bucket-replication --bucket tp-prod-payments-statements-000000000000`: role `tp-prod-payments-replication`, `DeleteMarkerReplication: Disabled`, `SseKmsEncryptedObjects: Enabled`, `ReplicaKmsKeyID` = the us-west-2 key.
  - `aws --region us-west-2 kms describe-key --key-id alias/tp-prod-data`: `MultiRegion: false`.
  - `aws --region us-west-2 s3api get-bucket-encryption --bucket tp-prod-payments-statements-dr-000000000000`: that key.
  - `aws iam get-role-policy --role-name tp-prod-payments-worker --policy-name failover` and `aws iam get-role-policy --role-name tp-prod-payments-worker --policy-name main` (unchanged).
  - Nothing else in us-west-2: `aws --region us-west-2 s3api list-buckets` and `aws --region us-west-2 kms list-aliases`.

## 5. Files read

- **Docs:** `README.md`, `docs/architecture.md`, `docs/conventions/naming.md`, `docs/adr/0001` through `0009`, every `docs/runbooks/*.md`.
- **Catalog:** `catalog/services.yaml`, `catalog/environments.yaml`.
- **Stacks:**
  - prod: every `main.tf`; `stacks/prod/payments/{main.tf,terraform.tf,stack.yaml,.terraform.lock.hcl}`; `stacks/prod/platform/{main.tf,terraform.tf,stack.yaml}`.
  - staging: `stacks/staging/payments/stack.yaml`, `stacks/staging/platform/{stack.yaml,terraform.tf}` (and compared staging and prod payments and platform files).
  - `stacks/dev/payments/main.tf` (head) and every `stack.yaml`.
- **Modules:** `modules/registry.lock`; `bucket/{v1.4,v1.5,v2.0,v2.1}`, `kms/v1.0`, `role/v2.0`, `context/v1.0`, `remote/v1.0`, `param/v2.0/main.tf`.
- **Tooling:**
  - `bin/planectl`, `planectl/{__init__,cli,registry,stacks,tofu,nodestroy,policy}.py`.
  - `gate/engine.py`, `gate/rules/{h1_registry,h2_catalog,h2_policy_tests,h3_waivers,h4_state_layout}.py`, `gate/rules/h5_migrations.py` (head).
  - `policies/*.rego`, `policies/lib/plan.rego`.
  - `deploy/deploy.py`, `deploy/components/{bootstrap,stacks,release,search_snapshots}.py`, `deploy/support.py` (parts), `.gitignore`.

Which files told me each cause:
- Cause 1: `docs/adr/0001-module-registry.md`, `gate/rules/h1_registry.py`, `planectl/registry.py`, `modules/*/`.
- Cause 2: `docs/adr/0008-data-keys.md`, `modules/bucket/v2.1/main.tf`, `modules/kms/v1.0/main.tf`, `stacks/prod/platform/*`.
- Cause 3: `stacks/prod/payments/*`, `modules/bucket/v2.1/main.tf`, `modules/role/v2.0/*`, `docs/conventions/naming.md`.
- Cause 4: `stacks/prod/payments/main.tf`, `docs/adr/0008-data-keys.md`.
- Cause 5: `docs/adr/0009-staging-parity.md`, `docs/runbooks/new-environment.md`, `stacks/staging/*`, `planectl/cli.py` (`env diff`).
