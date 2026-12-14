module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "orders" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/orders"
}

module "labels" {
  source = "../../../modules/queue/v0.9"
  name   = "tp-${var.env}-shipping-${var.settings.labels_queue}"
}

locals {
  orders_events = module.orders.outputs.events_queue_arn
}
