output "path" {
  description = "The tree's path, /tp/<env>/<service>/<path>: what a reader passes to GetParametersByPath."
  value       = local.root
}

output "path_arn" {
  description = "ARN of the tree's path. ssm:GetParametersByPath is authorized on it; grant it together with arn_pattern."
  value       = local.path_arn
}

output "arn_pattern" {
  description = "ARN pattern of every parameter in the tree (<path_arn>/*): for ssm:GetParameter and ssm:GetParameters on single values."
  value       = "${local.path_arn}/*"
}

output "names" {
  description = "Parameter name by key."
  value       = { for key, parameter in aws_ssm_parameter.this : key => parameter.name }
}

output "arns" {
  description = "Parameter ARN by key."
  value       = { for key, parameter in aws_ssm_parameter.this : key => parameter.arn }
}
