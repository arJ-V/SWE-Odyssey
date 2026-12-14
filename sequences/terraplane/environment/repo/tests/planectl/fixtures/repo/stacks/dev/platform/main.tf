module "alerts" {
  source = "../../../modules/topic/v1.0"
  name   = "tp-${var.env}-platform-alerts"
}

output "alerts_topic_arn" {
  value = module.alerts.arn
}
