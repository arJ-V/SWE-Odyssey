# media: product images and videos merchants upload, and the renditions shoppers are served.
# Service page: docs/services/media.md. On-call rules: docs/runbooks/service-media.md.
#
# One bucket holds both the originals (originals/<merchant>/<asset id>) and the renditions the processor
# makes from them (renditions/<asset id>/<profile>.<ext>). The asset index table says which renditions
# exist; the delivery role serves objects and never writes.
#
# The bucket sends its events to EventBridge (module "asset_notifications"). The processor's deployment,
# outside this repository, has the rule that starts a processor task for every original written under
# originals/; the rule runs as the trigger role below, the only role that may start the task.

module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

# --- data ----------------------------------------------------------------------------------------

# Originals and renditions. Versioning and expiry come from settings: dev keeps uploads for a short
# while only, prod keeps every original and the previous version of an overwritten one.
module "assets" {
  source      = "../../../modules/bucket/v2.0"
  context     = module.ctx
  purpose     = "assets"
  versioning  = var.settings.assets_versioning
  expire_days = var.settings.assets_expire_days
}

# One item per asset: merchant, content type, the original's key and checksum, and per rendition
# profile the key, size and state (pending, ready, failed).
module "asset_index" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "asset-index"

  hash_key = {
    name = "asset_id"
    type = "S"
  }
}

# Published when every rendition of an asset is ready, or when one has failed for good. Asset ids and
# rendition states only, no content and nothing about the merchant's customers: internal.
module "asset_events" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "asset-events"
  display_name = "Asset events"
  data_class   = "internal"
}

# The rendition profiles (sizes, formats, quality) the processor makes, as the name of a profile set in
# the processor's image. Written by media's release job; the stack only creates the parameter.
module "profiles" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "rendition-profiles"
  description = "Rendition profile set the processor applies (written by media's release job)"
}

# Every event of the assets bucket goes to EventBridge's default bus, where the processor's rule picks
# the originals (docs/services/media.md, "How an upload becomes renditions"). The bucket's only
# notification configuration: another destination is added here, never beside it.
module "asset_notifications" {
  source      = "../../../modules/bucket-notification/v1.0"
  bucket      = module.assets.name
  eventbridge = true
}

locals {
  # Region and account of this stack, from an ARN it owns (stacks declare no data sources).
  region  = element(split(":", module.asset_events.arn), 3)
  account = element(split(":", module.asset_events.arn), 4)
}

# --- roles ---------------------------------------------------------------------------------------

# Makes renditions: reads an original, writes its renditions and records the result in the index. The
# same image runs takedowns (docs/runbooks/service-media.md), which remove an asset's objects under both
# prefixes and, for legal takedowns in a versioned bucket, every version of them.
module "processor" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "processor"
  trust_services = ["ecs-tasks.amazonaws.com"]

  policies = {
    assets = [
      {
        actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"]
        resources = ["${module.assets.arn}/*"]
      },
      {
        actions   = ["s3:ListBucket", "s3:ListBucketVersions"]
        resources = [module.assets.arn]
      },
    ]
    index = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.asset_index.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.asset_events.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.profiles.arn]
      },
    ]
  }
}

# Serves objects to the CDN's origin requests. Reads only.
module "delivery" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "delivery"
  trust_services = ["lambda.amazonaws.com", "edgelambda.amazonaws.com"]

  policies = {
    serve = [
      {
        actions   = ["s3:GetObject"]
        resources = ["${module.assets.arn}/*"]
      },
      {
        actions   = ["dynamodb:GetItem"]
        resources = [module.asset_index.arn]
      },
    ]
  }
}

# Assumed by EventBridge when the processor's rule matches a new original: starts a processor task and
# hands it the processor role. It can start that task definition only, and pass that role only.
module "trigger" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "trigger"
  trust_services = ["events.amazonaws.com"]

  policies = {
    run = [
      {
        actions   = ["ecs:RunTask"]
        resources = ["arn:aws:ecs:${local.region}:${local.account}:task-definition/${module.ctx.name_prefix}-processor:*"]
      },
      {
        actions   = ["iam:PassRole"]
        resources = [module.processor.arn]
      },
    ]
  }
}

# Media's release job: writes the profile set's name once a processor image with that set is deployed.
# The only writer of the parameter.
module "release" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "release"
  trust_services = ["codebuild.amazonaws.com"]

  policies = {
    profiles = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.profiles.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "assets_bucket" {
  value = module.assets.name
}

output "assets_bucket_arn" {
  value = module.assets.arn
}

output "asset_index_table_arn" {
  value = module.asset_index.arn
}

output "asset_events_topic_arn" {
  value = module.asset_events.arn
}

output "processor_role_arn" {
  value = module.processor.arn
}

output "delivery_role_arn" {
  value = module.delivery.arn
}

output "release_role_arn" {
  value = module.release.arn
}

# The role the processor's EventBridge rule runs as.
output "trigger_role_arn" {
  value = module.trigger.arn
}
