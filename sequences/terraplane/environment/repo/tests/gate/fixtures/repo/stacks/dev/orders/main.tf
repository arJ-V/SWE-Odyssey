module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "events" {
  source = "../../../modules/queue/v1.0"
  name   = "tp-${var.env}-orders-events"
  tags   = module.ctx.tags
}

output "events_queue_arn" {
  value = module.events.arn
}
