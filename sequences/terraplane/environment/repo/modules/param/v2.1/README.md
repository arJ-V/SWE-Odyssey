# param/v2.1

An SSM parameter `/tp/<env>/<service>/<purpose>` whose value the stack owns, with a `data-class` tag.
Confidential and restricted values are SecureString.

```hcl
module "plans_table" {
  source      = "../../../modules/param/v2.1"
  context     = module.ctx
  purpose     = "plans-table"
  value       = module.pricing.outputs.plans_table_name
  data_class  = "internal"
  description = "Pricing's plans table the entitlements job reads"
}
```

## v2.0 or v2.1

The two versions answer different questions, and both stay current.

- **param/v2.0** creates a parameter and leaves its value alone (`ignore_changes = [value]`). The value
  belongs to a process that runs after the stack: a release job that writes the version it deployed, a
  rotation job that writes the new key id. The stack's `initial_value` is a placeholder until that
  process first runs, and a plan never shows the value.
- **param/v2.1** sets the value on every apply. The value belongs to the repository: a setting from
  `stack.yaml`, or another module's output (a table name, a topic ARN, another stack's output read
  through `remote/v1.0`). A value changed anywhere else shows in the next plan and is set back.

A new module version manages every value it sets (`docs/runbooks/module-release.md`), so v2.1 has no
`ignore_changes`. Moving a v2.0 parameter to v2.1 therefore moves its value into the repository: the
writer stops writing (its role loses `ssm:PutParameter`), and the value it last wrote goes into the
caller's settings, so that the first plan on v2.1 is empty. A parameter whose writer must keep writing
stays on v2.0.

## Inputs

| Input | |
|---|---|
| `purpose` | the name under `/tp/<env>/<service>/`; lowercase words joined by hyphens, levels separated by `/` (`SSM-NAME-001`) |
| `value` | the value; not empty (SSM stores no empty value) |
| `data_class` | `public`, `internal`, `confidential` or `restricted`; required |
| `type` | `String` (default) or `StringList`; confidential and restricted values are always `SecureString` |
| `kms_key_id` | the key of a SecureString; unset means `alias/aws/ssm`, enough for confidential; restricted needs a customer-managed key |
| `tier` | `Standard` (default) or `Advanced` (values over 4 KB); never Intelligent-Tiering, which would change the tier behind the stack |
| `allowed_pattern` | a regular expression SSM enforces on every write; the module checks the stack's own value against it before planning |
| `description` | what reads the value |

A secret's value never belongs in the repository, whatever its class: such a parameter is written by
the system that owns the secret, and is not this module's.

## Reading the value

Grant `ssm:GetParameter` on the `arn` output. A SecureString on a customer-managed key also needs
`kms:Decrypt` on the key. A reader that caches the value can compare the `version` output (it changes
with every new value) to know when to reload.

## Moving a caller from v2.0

1. Read the value that runs (`aws ssm get-parameter`), and put it in the caller's settings, or derive it
   from the output it should follow.
2. Change `source`, drop `initial_value`, add `value` and `data_class`.
3. Remove `ssm:PutParameter` from the writer's role, in the same change.

The parameter keeps its address (`aws_ssm_parameter.this`) and name; with the value that runs in the
code the plan only adds the `data-class` tag.
