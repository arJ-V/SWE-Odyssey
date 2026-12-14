# fraud: scores every payment before it is captured, keeps the rules and the block list analysts maintain,
# and holds the review cases. Service page: docs/services/fraud.md. On-call rules:
# docs/runbooks/service-fraud.md.
#
# Reads payments' outputs (the ledger table) through modules/remote/v1.0, so stack.yaml lists
# "<env>/payments" under `after` and planectl applies payments first. The scorer and the chargeback
# handler read an account's ledger history; neither writes the ledger, which is payments'.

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
  # The ledger table, as payments exports it. Payments exports the ARN only; the table's name is the
  # ARN's last part. The scorer, the review tool and the chargeback handler read the name from the config
  # tree below (ledger-table), so the table they query is always the one their roles are granted.
  ledger_table_arn  = module.payments.outputs.ledger_table_arn
  ledger_table_name = element(split("/", local.ledger_table_arn), 1)
}

# --- data ----------------------------------------------------------------------------------------

# One item per scored payment: the score, the model version that produced it, the rules that fired, the
# decision (allow, review, decline) and, once known, the outcome label (chargeback, refund, clean) the
# training export reads. Written once by the scorer; the label is added later.
module "scores" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "scores"

  hash_key = {
    name = "payment_id"
    type = "S"
  }
}

# The rules analysts write: an expression over the payment and its features, an action (review or
# decline), whether it is enabled, and who last changed it. The scorer loads every enabled rule at start
# and again whenever the rules-version marker changes.
module "rules" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "rules"

  hash_key = {
    name = "rule_id"
    type = "S"
  }
}

# Subjects that are declined outright: a card fingerprint, a hashed e-mail address or a device id,
# written as "<kind>:<value>". Each item names the case that put it there and when it expires.
module "blocklist" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "blocklist"

  hash_key = {
    name = "subject"
    type = "S"
  }
}

# Counters per subject and time window ("1h#<hour>", "1d#<day>"): payments attempted, declined, distinct
# cards per device. The scorer increments them on every payment and reads them as features.
module "velocity" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "velocity"

  hash_key = {
    name = "subject"
    type = "S"
  }

  range_key = {
    name = "window"
    type = "S"
  }
}

# Review cases: a payment held for review, or a chargeback that arrived for a payment the scorer
# allowed. An analyst works the case to an outcome (released, declined, blocked).
module "cases" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "cases"

  hash_key = {
    name = "case_id"
    type = "S"
  }
}

# One message per decision and per case outcome. Checkout holds an order on "review" and releases or
# cancels it on the case's outcome; nobody else may treat a decision as final before the outcome. A
# decision names the payment, the account and the rules that fired: confidential, so encrypted (SNS's
# AWS-managed key; subscribers are queues of this account).
module "decisions" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "decisions"
  display_name = "Fraud decisions"
  data_class   = "confidential"
}

# The model the scorer loads, as a version of the model registry outside this repository. Written by
# fraud's model release job after the shadow run passes; the stack only creates the parameter.
module "model_version" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "model-version"
  description = "Model version the scorer loads (written by fraud's model release job)"
}

# The review and decline thresholds, as a small JSON document. Written by the review tool when two
# analysts approve a change; the scorer reads it on every payment (cached for a minute).
module "thresholds" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "thresholds"
  description = "Review and decline score thresholds (written by the review tool after two approvals)"
}

# Changes whenever an analyst saves a rule; the scorer reloads the rules table when it does.
module "rules_version" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "rules-version"
  description = "Marker the review tool bumps on every rule change; the scorer reloads rules on a new value"
}

# The names the scorer, the review tool and the chargeback handler load at start, as one tree
# (/tp/<env>/fraud/config/...): the tables they use, the ledger they read and the topic they publish on.
# The stack sets every value; a name that changes here reaches the services on their next start.
module "config" {
  source      = "../../../modules/ssm-tree/v1.0"
  context     = module.ctx
  path        = "config"
  data_class  = "internal"
  description = "Resource names fraud's services load at start"

  values = {
    "ledger-table"    = local.ledger_table_name
    "scores-table"    = module.scores.name
    "rules-table"     = module.rules.name
    "blocklist-table" = module.blocklist.name
    "velocity-table"  = module.velocity.name
    "cases-table"     = module.cases.name
    "decisions-topic" = module.decisions.arn
  }
}

# --- roles ---------------------------------------------------------------------------------------

# Scores a payment while checkout waits: reads the account's recent ledger entries (one query by
# account), the rules, the block list and the counters, writes the score and publishes the decision.
module "scorer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "scorer"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    ledger = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [local.ledger_table_arn]
      },
    ]
    score = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Scan"]
        resources = [module.rules.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem"]
        resources = [module.blocklist.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"]
        resources = [module.velocity.arn]
      },
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.scores.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.decisions.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.model_version.arn, module.thresholds.arn, module.rules_version.arn]
      },
    ]
    config = [
      {
        actions   = ["ssm:GetParametersByPath"]
        resources = [module.config.path_arn]
      },
      {
        actions   = ["ssm:GetParameter", "ssm:GetParameters"]
        resources = [module.config.arn_pattern]
      },
    ]
  }
}

# The analysts' review tool: works cases, reads the payment's score and the account's ledger history,
# maintains rules, the block list and the thresholds, and publishes a case's outcome.
module "review" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "review"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    cases = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.cases.arn]
      },
      {
        actions   = ["dynamodb:GetItem"]
        resources = [module.scores.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.decisions.arn]
      },
    ]
    ledger = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [local.ledger_table_arn]
      },
    ]
    rules = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Scan", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.rules.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem"]
        resources = [module.blocklist.arn]
      },
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.thresholds.arn, module.rules_version.arn]
      },
    ]
    config = [
      {
        actions   = ["ssm:GetParametersByPath"]
        resources = [module.config.path_arn]
      },
      {
        actions   = ["ssm:GetParameter", "ssm:GetParameters"]
        resources = [module.config.arn_pattern]
      },
    ]
  }
}

# Chargeback notifications from the processors: finds the original payment in the ledger, opens a case,
# labels the score for training, and blocks the card when the reason code is fraud.
module "chargebacks" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "chargebacks"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    main = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [local.ledger_table_arn]
      },
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.cases.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        resources = [module.scores.arn]
      },
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.blocklist.arn]
      },
    ]
    config = [
      {
        actions   = ["ssm:GetParametersByPath"]
        resources = [module.config.path_arn]
      },
      {
        actions   = ["ssm:GetParameter", "ssm:GetParameters"]
        resources = [module.config.arn_pattern]
      },
    ]
  }
}

# Fraud's model release job: writes the model version once a shadow run of the new model has passed. The
# only writer of model-version. Reads scores to compare the shadow run with production decisions.
module "model_release" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "model-release"
  trust_services = ["codebuild.amazonaws.com"]

  policies = {
    release = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.model_version.arn]
      },
      {
        actions   = ["dynamodb:Query", "dynamodb:Scan"]
        resources = [module.scores.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "decisions_topic_arn" {
  value = module.decisions.arn
}

output "scores_table" {
  value = module.scores.name
}

output "cases_table" {
  value = module.cases.name
}

# The ledger table the scorer and the review tool are configured with (and granted).
output "ledger_table" {
  value = local.ledger_table_name
}

# The config tree's path (GetParametersByPath).
output "config_path" {
  value = module.config.path
}

output "scorer_role_arn" {
  value = module.scorer.arn
}

output "review_role_arn" {
  value = module.review.arn
}
