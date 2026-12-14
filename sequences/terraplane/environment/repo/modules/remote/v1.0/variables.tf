variable "stack" {
  type        = string
  description = "The stack whose outputs to read, as <env>/<service>, usually in the reading stack's own environment (\"$${var.env}/<service>\"). List it under `after` in your stack.yaml."
}
