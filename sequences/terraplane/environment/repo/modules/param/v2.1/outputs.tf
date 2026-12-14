output "name" {
  description = "Parameter name."
  value       = aws_ssm_parameter.this.name
}

output "arn" {
  description = "Parameter ARN: grant ssm:GetParameter on it (and kms:Decrypt on its key for a SecureString on a customer-managed key)."
  value       = aws_ssm_parameter.this.arn
}

output "type" {
  description = "String, StringList or SecureString."
  value       = aws_ssm_parameter.this.type
}

output "version" {
  description = "The parameter's version: changes with every write of a new value."
  value       = aws_ssm_parameter.this.version
}
