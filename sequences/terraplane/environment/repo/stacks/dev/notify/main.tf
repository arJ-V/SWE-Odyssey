module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "fanout" {
  source  = "../../../modules/topic/v2.0"
  context = module.ctx
  purpose = "fanout"
}

module "outbound" {
  source  = "../../../modules/queue/v2.1"
  context = module.ctx
  purpose = "outbound"

  subscription = {
    topic_arn = module.fanout.arn
  }
}

output "fanout_topic_arn" {
  value = module.fanout.arn
}

output "outbound_queue_url" {
  value = module.outbound.url
}
