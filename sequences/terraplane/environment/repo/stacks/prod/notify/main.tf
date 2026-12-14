module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "fanout" {
  source = "../../../modules/topic/v1.1"
  name   = "tp-prod-notify-fanout"
  tags   = module.ctx.tags
}

module "outbound" {
  source              = "../../../modules/queue/v1.2"
  name                = "tp-prod-notify-outbound"
  tags                = module.ctx.tags
  subscribe           = true
  subscribe_topic_arn = module.fanout.arn
  depends_on          = [module.fanout]
}

output "fanout_topic_arn" {
  value = module.fanout.arn
}

output "outbound_queue_url" {
  value = module.outbound.url
}
