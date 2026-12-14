module "events" {
  source            = "../../../modules/queue/v1.0"
  name              = "tp-${var.env}-orders-events"
  retention_seconds = var.settings.events_retention_seconds
}

module "orders" {
  source = "../../../modules/table/v1.0"
  name   = "tp-${var.env}-orders-orders"
}

output "orders_queue_url" {
  value = module.events.url
}

output "orders_table_arn" {
  value = module.orders.arn
}
