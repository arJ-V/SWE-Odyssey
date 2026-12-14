output "arn" {
  description = "Topic ARN."
  value       = aws_sns_topic.this.arn
}

output "name" {
  description = "Topic name."
  value       = aws_sns_topic.this.name
}

output "kms_key_id" {
  description = "Key the topic is encrypted with (null when it is not). Publishers need kms:GenerateDataKey and kms:Decrypt on a customer-managed key; subscribers that are AWS services need them in the key policy."
  value       = aws_sns_topic.this.kms_master_key_id
}

output "data_class" {
  description = "The topic's data class."
  value       = var.data_class
}
