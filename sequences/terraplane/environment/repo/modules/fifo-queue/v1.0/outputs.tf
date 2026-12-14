output "url" {
  description = "Queue URL."
  value       = aws_sqs_queue.this.id
}

output "arn" {
  description = "Queue ARN."
  value       = aws_sqs_queue.this.arn
}

output "name" {
  description = "Queue name (ends in .fifo)."
  value       = aws_sqs_queue.this.name
}

output "dlq_url" {
  description = "Dead-letter queue URL."
  value       = aws_sqs_queue.dlq.id
}

output "dlq_arn" {
  description = "Dead-letter queue ARN. A role that redrives messages back (StartMessageMoveTask) needs it as well as the queue's."
  value       = aws_sqs_queue.dlq.arn
}

output "subscription_arn" {
  description = "ARN of the topic subscription (null without one)."
  value       = one(aws_sns_topic_subscription.this[*].arn)
}
