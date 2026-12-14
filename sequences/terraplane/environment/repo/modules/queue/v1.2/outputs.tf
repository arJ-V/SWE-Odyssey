output "url" {
  description = "Queue URL."
  value       = aws_sqs_queue.queue.id
}

output "arn" {
  description = "Queue ARN."
  value       = aws_sqs_queue.queue.arn
}

output "name" {
  description = "Queue name."
  value       = aws_sqs_queue.queue.name
}

output "dlq_arn" {
  description = "Dead-letter queue ARN (null without one)."
  value       = one(aws_sqs_queue.dead_letter[*].arn)
}
