output "arn" {
  description = "Topic ARN."
  value       = aws_sns_topic.topic.arn
}

output "name" {
  description = "Topic name."
  value       = aws_sns_topic.topic.name
}
