module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "alerts" {
  source     = "../../../modules/topic/v2.1"
  context    = module.ctx
  purpose    = "alerts"
  data_class = "internal"
}
