# Role, v2: <name_prefix>-<purpose>, assumable by the given services, with one inline policy per entry
# of `policies` (aws_iam_role_policy.this["<policy name>"]).

resource "aws_iam_role" "this" {
  name = "${var.context.name_prefix}-${var.purpose}"
  tags = var.context.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = var.trust_services }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "this" {
  for_each = var.policies
  name     = each.key
  role     = aws_iam_role.this.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [for statement in each.value : {
      Effect   = "Allow"
      Action   = statement.actions
      Resource = statement.resources
    }]
  })
}
