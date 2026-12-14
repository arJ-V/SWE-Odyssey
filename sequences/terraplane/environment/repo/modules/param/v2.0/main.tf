# Parameter, v2: an SSM String parameter /tp/<env>/<service>/<purpose>. The stack creates it; its value
# is written by the process that owns it (a release pipeline, an operator), so the stack ignores
# later changes to the value.

resource "aws_ssm_parameter" "this" {
  name        = "/tp/${var.context.env}/${var.context.service}/${var.purpose}"
  type        = "String"
  value       = var.initial_value
  description = var.description
  tags        = var.context.tags

  lifecycle {
    ignore_changes = [value]
  }
}
