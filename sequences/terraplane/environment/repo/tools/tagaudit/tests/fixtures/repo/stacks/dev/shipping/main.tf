module "context" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "labels" {
  source = "../../../modules/queue/v1.0"
  name   = "tp-${var.env}-shipping-labels"
  tags   = module.context.tags
}
