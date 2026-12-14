module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "alerts" {
  source  = "../../../modules/topic/v2.0"
  context = module.ctx
  purpose = "alerts"
}

module "release" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "release"
  description = "Release currently deployed to this environment (written by the release pipeline)"
}

output "alerts_topic_arn" {
  value = module.alerts.arn
}

output "release_parameter" {
  value = module.release.name
}
