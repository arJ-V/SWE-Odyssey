variable "env" {
  type        = string
  description = "Environment of the calling stack: var.env, which planectl sets from stack.yaml."
}

variable "service" {
  type        = string
  description = "Service of the calling stack, as listed in catalog/services.yaml: var.service, from stack.yaml."
}
