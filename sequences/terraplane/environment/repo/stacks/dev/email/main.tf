# email: transactional e-mail other services ask for, the daily and weekly digests, the suppression list,
# and bounce and complaint handling. Service page: docs/services/email.md. On-call rules:
# docs/runbooks/service-email.md.
#
# Reads notify's outputs (the fan-out topic) through modules/remote/v1.0, so stack.yaml lists
# "<env>/notify" under `after` and planectl applies notify first. The digest queue is a second
# subscriber of notify's fan-out topic, next to notify's own outbound queue; the subscription lives in
# this stack's state and belongs to email, the topic belongs to notify.

module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "notify" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/notify"
}

locals {
  # SES identities are account resources outside this repository; their ARNs need the account id, which
  # the stack takes from an ARN it already has rather than from a data source (stacks declare none).
  account_id     = element(split(":", module.notify.outputs.fanout_topic_arn), 4)
  ses_identities = "arn:aws:ses:us-east-1:${local.account_id}:identity/*"
}

# --- digests -------------------------------------------------------------------------------------

# Every notification notify fans out also reaches this queue. The collector keeps those it may put in a
# digest (an account that opted in, a template marked digest-eligible) and deletes the rest. Visibility
# and retention come from settings.
#
# No dead-letter queue: a message the collector keeps failing on stays until its retention ends and is
# then dropped. A digest is a summary of notifications the customer has already received through
# notify, so a lost entry costs a line in a digest, not a message; the collector's error rate and the
# queue's age alarm are what on-call watches (docs/runbooks/service-email.md).
module "digest" {
  source             = "../../../modules/queue/v2.1"
  context            = module.ctx
  purpose            = "digest"
  visibility_timeout = var.settings.digest_visibility_timeout
  retention_seconds  = var.settings.digest_retention_seconds
  dlq                = null

  subscription = {
    topic_arn = module.notify.outputs.fanout_topic_arn
  }
}

# One item per account and digest period ("d#<date>", "w#<week>"): the notifications collected for it so
# far. The mailer sends the period's digest and deletes the item.
module "digests" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "digests"

  hash_key = {
    name = "account_id"
    type = "S"
  }

  range_key = {
    name = "period"
    type = "S"
  }
}

# One item per account: digest frequency (off, daily, weekly), the hour to send at, the locale. Written
# by the support console and by the preference page through the sender API.
module "preferences" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "preferences"

  hash_key = {
    name = "account_id"
    type = "S"
  }
}

# --- sending -------------------------------------------------------------------------------------

# Addresses nothing is sent to, keyed by the SHA-256 of the lower-cased address: hard bounces,
# complaints and unsubscribes from every e-mail. Every send checks it first.
module "suppressions" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "suppressions"

  hash_key = {
    name = "address_hash"
    type = "S"
  }
}

# One item per message sent: the provider's message id, the template, the account, the requesting
# service, and the delivery state the feedback handler updates (sent, delivered, bounced, complained).
module "sends" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "sends"

  hash_key = {
    name = "message_id"
    type = "S"
  }
}

# SES publishes delivery, bounce and complaint notifications for the sending identity here (the
# identity's notification settings are SES configuration, outside this repository). The feedback
# handler is its only subscriber.
module "feedback" {
  source       = "../../../modules/topic/v2.0"
  context      = module.ctx
  purpose      = "feedback"
  display_name = "E-mail feedback"
}

# The SES identity (a verified domain) messages are sent from, by name. Written by email's release job
# when a domain is verified; the stack only creates the parameter.
module "sender_identity" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "sender-identity"
  description = "SES identity e-mail is sent from (written by email's release job)"
}

# The template bundle the sender and the mailer render with, as a version of the bundle built with the
# application. Written by email's release job after the bundle's render tests pass.
module "templates_version" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "templates-version"
  description = "Template bundle version the sender and mailer render with (written by email's release job)"
}

# --- roles ---------------------------------------------------------------------------------------

# The sender API: other services ask it to send one transactional e-mail (receipt, password reset,
# order update). Checks suppressions, renders, sends, records the send.
module "sender" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "sender"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    send = [
      {
        actions   = ["ses:SendEmail", "ses:SendRawEmail"]
        resources = [local.ses_identities]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem"]
        resources = [module.suppressions.arn]
      },
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.sends.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.preferences.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.sender_identity.arn, module.templates_version.arn]
      },
    ]
  }
}

# Consumes the digest queue: for each notification, checks the account's preference and the template,
# and appends it to the account's open digest item.
module "digest_collector" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "digest-collector"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    queue = [
      {
        actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility"]
        resources = [module.digest.arn]
      },
    ]
    digests = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        resources = [module.digests.arn]
      },
      {
        actions   = ["dynamodb:GetItem"]
        resources = [module.preferences.arn]
      },
    ]
  }
}

# Sends the digests that are due (hourly; a digest is due at the account's chosen hour), then deletes
# the digest item.
module "digest_mailer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "digest-mailer"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    send = [
      {
        actions   = ["ses:SendEmail", "ses:SendRawEmail"]
        resources = [local.ses_identities]
      },
      {
        actions   = ["dynamodb:Query", "dynamodb:Scan", "dynamodb:DeleteItem"]
        resources = [module.digests.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem"]
        resources = [module.preferences.arn, module.suppressions.arn]
      },
      {
        actions   = ["dynamodb:PutItem"]
        resources = [module.sends.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.sender_identity.arn, module.templates_version.arn]
      },
    ]
  }
}

# Handles SES feedback from the feedback topic: suppresses an address on a hard bounce or a complaint and
# records the delivery state of the send.
module "feedback_handler" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "feedback-handler"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    main = [
      {
        actions   = ["dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.suppressions.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        resources = [module.sends.arn]
      },
    ]
  }
}

# The support console: looks up what was sent to a customer, lifts a suppression the customer asked to
# lift (after the address confirms), and changes digest preferences on the customer's behalf.
module "support" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "support"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    support = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:DeleteItem"]
        resources = [module.suppressions.arn]
      },
      {
        actions   = ["dynamodb:GetItem"]
        resources = [module.sends.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        resources = [module.preferences.arn]
      },
    ]
  }
}

# Email's release job: writes the sender identity and the template bundle version. The only writer of
# both parameters.
module "release" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "release"
  trust_services = ["codebuild.amazonaws.com"]

  policies = {
    release = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.sender_identity.arn, module.templates_version.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "digest_queue_url" {
  value = module.digest.url
}

output "feedback_topic_arn" {
  value = module.feedback.arn
}

output "suppressions_table" {
  value = module.suppressions.name
}

output "sends_table" {
  value = module.sends.name
}

output "sender_role_arn" {
  value = module.sender.arn
}
