# reconciliation: matches the payments ledger against the processors' settlement files and the merchants'
# monthly statements, records every difference as a break, and keeps the month-end close papers.
# Service page: docs/services/reconciliation.md. On-call rules: docs/runbooks/service-reconciliation.md.
#
# Reads payments' outputs (the ledger table and the statements bucket) through modules/remote/v1.0, so
# stack.yaml lists "<env>/payments" under `after` and planectl applies payments first. Reconciliation
# only reads payments' data: it never writes the ledger or a statement. A difference is a break here,
# and payments corrects its own data.

module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "payments" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/payments"
}

locals {
  # The ledger table, as payments exports it. Payments exports the ARN only; the name the matcher is
  # configured with is the ARN's last part (output ledger_table below).
  ledger_table_arn  = module.payments.outputs.ledger_table_arn
  ledger_table_name = element(split("/", local.ledger_table_arn), 1)

  # The statements bucket, as payments exports it (by name; an S3 bucket's ARN is derived from it).
  statements_bucket     = module.payments.outputs.statements_bucket
  statements_bucket_arn = "arn:aws:s3:::${local.statements_bucket}"
}

# --- data ----------------------------------------------------------------------------------------

# Close papers and run reports: the settlement files as received (settlement-files/<processor>/<date>/),
# each run's break report (runs/<run id>/) and the month-end close pack finance signs
# (close/<period>/). Versioning and expiry come from settings: dev keeps a month, prod keeps every
# version for the retention finance is bound to.
module "reports" {
  source      = "../../../modules/bucket/v2.0"
  context     = module.ctx
  purpose     = "reports"
  versioning  = var.settings.reports_versioning
  expire_days = var.settings.reports_expire_days
}

# One item per run: the period and processor it covers, when it started and finished, how many ledger
# entries, settlement lines and statements it read, how many breaks it found, and its state.
module "runs" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "runs"

  hash_key = {
    name = "run_id"
    type = "S"
  }
}

# One item per settlement line a processor reported, as imported: amount, currency, fee, the processor's
# reference and the payment reference it names.
module "settlements" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "settlements"

  hash_key = {
    name = "settlement_id"
    type = "S"
  }

  range_key = {
    name = "line_id"
    type = "S"
  }
}

# Which settlement line each ledger entry was matched to ("<account id>#<entry id>" -> line). A ledger
# entry is matched at most once; a second match for the same entry is a break, not an overwrite.
module "matches" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "matches"

  hash_key = {
    name = "entry_key"
    type = "S"
  }
}

# The breaks of a run: an entry with no settlement line, a line with no entry, an amount or currency
# that differs, or a statement whose closing balance the ledger does not reproduce. Finance resolves
# each one (explained, corrected by payments, written off) in the review tool.
module "breaks" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "breaks"

  hash_key = {
    name = "run_id"
    type = "S"
  }

  range_key = {
    name = "break_id"
    type = "S"
  }
}

# One message when a run finishes (with its break count) and one when a period is closed. Finance's
# on-call reads them; payments subscribes to learn of breaks that need a correction. Run ids and counts,
# no amounts and no merchant data: internal.
module "run_events" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "run-events"
  display_name = "Reconciliation runs"
  data_class   = "internal"
}

# The tolerance set the matcher applies (rounding, fee differences, timing windows), by name. Written by
# reconciliation's release job once finance has approved the set; the stack only creates the parameter.
module "tolerances" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "tolerances"
  description = "Tolerance set the matcher applies (written by reconciliation's release job)"
}

# --- roles ---------------------------------------------------------------------------------------

# Fetches the processors' settlement files (from the processors, outside AWS), keeps each file as
# received in the reports bucket and writes its lines to the settlements table.
module "importer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "importer"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    main = [
      {
        actions   = ["s3:PutObject"]
        resources = ["${module.reports.arn}/settlement-files/*"]
      },
      {
        actions   = ["dynamodb:PutItem", "dynamodb:BatchWriteItem"]
        resources = [module.settlements.arn]
      },
    ]
  }
}

# The daily run: for each merchant with a statement for the period, queries the account's ledger
# entries, matches them with the settlement lines, checks the statement's closing balance against the
# ledger, records matches and breaks, writes the run's report and announces the result.
module "matcher" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "matcher"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    payments = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [local.ledger_table_arn]
      },
      {
        actions   = ["s3:GetObject"]
        resources = ["${local.statements_bucket_arn}/*"]
      },
      {
        actions   = ["s3:ListBucket"]
        resources = [local.statements_bucket_arn]
      },
    ]
    runs = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [module.settlements.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
        resources = [module.matches.arn]
      },
      {
        actions   = ["dynamodb:PutItem", "dynamodb:BatchWriteItem"]
        resources = [module.breaks.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.runs.arn]
      },
      {
        actions   = ["s3:PutObject"]
        resources = ["${module.reports.arn}/runs/*"]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.run_events.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.tolerances.arn]
      },
    ]
  }
}

# Finance's review tool: lists a run's breaks, opens the entry, the settlement line and the statement
# behind each, and records the resolution. Reads only, except the resolution fields of a break.
module "reviewer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "reviewer"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    breaks = [
      {
        actions   = ["dynamodb:Query", "dynamodb:UpdateItem"]
        resources = [module.breaks.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"]
        resources = [module.runs.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [module.settlements.arn, module.matches.arn]
      },
      {
        actions   = ["s3:GetObject"]
        resources = ["${module.reports.arn}/*"]
      },
    ]
    payments = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [local.ledger_table_arn]
      },
      {
        actions   = ["s3:GetObject"]
        resources = ["${local.statements_bucket_arn}/*"]
      },
    ]
  }
}

# Month-end close: checks that every run of the period is finished and every break resolved, assembles
# the close pack from the runs' reports and writes it under close/<period>/. Publishes the close.
module "close" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "close"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    main = [
      {
        actions   = ["dynamodb:Query", "dynamodb:Scan"]
        resources = [module.runs.arn, module.breaks.arn]
      },
      {
        actions   = ["s3:ListBucket"]
        resources = [module.reports.arn]
      },
      {
        actions   = ["s3:GetObject"]
        resources = ["${module.reports.arn}/runs/*"]
      },
      {
        actions   = ["s3:PutObject"]
        resources = ["${module.reports.arn}/close/*"]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.run_events.arn]
      },
    ]
  }
}

# Reconciliation's release job: writes the tolerance set's name once finance has approved it. The only
# writer of the parameter.
module "release" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "release"
  trust_services = ["codebuild.amazonaws.com"]

  policies = {
    tolerances = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.tolerances.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "reports_bucket" {
  value = module.reports.name
}

output "run_events_topic_arn" {
  value = module.run_events.arn
}

output "breaks_table" {
  value = module.breaks.name
}

# What the matcher and the review tool are configured with (and granted): payments' ledger table and
# statements bucket in this environment.
output "ledger_table" {
  value = local.ledger_table_name
}

output "statements_bucket" {
  value = local.statements_bucket
}

output "matcher_role_arn" {
  value = module.matcher.arn
}
