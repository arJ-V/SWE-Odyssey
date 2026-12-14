# ssm-tree/v1.0

A set of SSM parameters under one path, `/tp/<env>/<service>/<path>/<key>`, one per entry of `values`,
all with the same `data-class` tag. For configuration an application loads in one call at start-up
(`GetParametersByPath`), such as the names of the tables and topics it works with.

```hcl
module "config" {
  source      = "../../../modules/ssm-tree/v1.0"
  context     = module.ctx
  path        = "config"
  data_class  = "internal"
  description = "Resource names the scorer loads at start"

  values = {
    "scores-table"    = module.scores.name
    "decisions-topic" = module.decisions.arn
  }
}
```

## Why a tree

A service that reads ten names parameter by parameter makes ten calls at every start, and its role
lists ten ARNs. A tree is one `GetParametersByPath` (paged by ten) and one grant on the tree's path,
and adding a name to the tree needs no new grant. The values are the stack's, as with `param/v2.1`:
every apply sets them, a value changed by hand shows in the next plan, and a key removed from `values`
removes its parameter.

A tree is not a place for values someone writes after the stack has run (release markers, key ids):
those are single `param/v2.0` parameters, each with its writer.

## Grants

A reader needs both outputs:

```hcl
      {
        actions   = ["ssm:GetParametersByPath"]
        resources = [module.config.path_arn]
      },
      {
        actions   = ["ssm:GetParameter", "ssm:GetParameters"]
        resources = [module.config.arn_pattern]
      },
```

`GetParametersByPath` is authorized on the path's ARN itself; `arn_pattern` (`<path_arn>/*`) covers the
parameters below it. A confidential or restricted tree on a customer-managed key also needs
`kms:Decrypt` on the key.

The path ARN is built from the provider's region and the caller's account, so a stack whose provider is
in another region (a replica in us-west-2) gets that region's ARN.

## Inputs

| Input | |
|---|---|
| `path` | one or more levels under `/tp/<env>/<service>/`; lowercase words joined by hyphens |
| `values` | key -> value, 1 to 100 entries; keys are lowercase words joined by hyphens and may add levels (`limits/max-items`); values are not empty |
| `data_class` | the class of every value; confidential and restricted trees are SecureString |
| `kms_key_id` | the key of a SecureString tree; required for restricted |
| `description` | what reads the tree; each parameter's description is this and its key |

Values of different classes are different trees: a confidential value in an internal tree would be
readable as plain text by every reader of the tree.

## Resource addresses

`aws_ssm_parameter.this["<key>"]`. Renaming a key is a delete and a create of that parameter; readers
that list the path see the new key on their next start.
