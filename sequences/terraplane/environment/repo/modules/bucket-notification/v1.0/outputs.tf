output "bucket" {
  description = "The bucket whose notifications this configuration is."
  value       = aws_s3_bucket_notification.this.bucket
}

output "eventbridge" {
  description = "Whether the bucket's events go to EventBridge."
  value       = aws_s3_bucket_notification.this.eventbridge
}

output "destinations" {
  description = "Configuration ids by kind of destination."
  value = {
    topics    = keys(var.topics)
    queues    = keys(var.queues)
    functions = keys(var.functions)
  }
}
