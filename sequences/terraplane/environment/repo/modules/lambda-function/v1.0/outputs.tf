output "name" {
  description = "Function name."
  value       = aws_lambda_function.this.function_name
}

output "arn" {
  description = "Function ARN (unqualified: invocations run $LATEST)."
  value       = aws_lambda_function.this.arn
}

output "role_arn" {
  description = "Execution role ARN. Whoever deploys the function passes this role to Lambda (iam:PassRole on this ARN, nothing wider: policies/passrole.rego)."
  value       = aws_iam_role.this.arn
}

output "role_name" {
  description = "Execution role name."
  value       = aws_iam_role.this.name
}

output "log_group" {
  description = "The function's log group."
  value       = aws_cloudwatch_log_group.this.name
}
