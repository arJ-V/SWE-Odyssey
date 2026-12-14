module "orders" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/orders"
}

module "shipments" {
  source = "../../../modules/queue/v0.9"
  name   = "tp-${var.env}-shipping-shipments"
}

locals {
  orders_queue = module.orders.outputs.orders_queue_url
  orders_table = module.orders.outputs["orders_table_arn"]
  stream       = module.orders.outputs.orders_table_stream
}
