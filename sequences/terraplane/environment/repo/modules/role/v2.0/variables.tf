variable "context" {
  type = object({
    env         = string
    service     = string
    name_prefix = string
    tags        = map(string)
  })
  description = "The stack's context: pass module.ctx (modules/context/v1.0). Names and tags come from it."
}

variable "purpose" {
  type        = string
  description = "What the role does. The role is <name_prefix>-<purpose>."
}

variable "trust_services" {
  type        = list(string)
  description = "Service principals that may assume the role, e.g. [\"lambda.amazonaws.com\"]."
}

variable "policies" {
  type = map(list(object({
    actions   = list(string)
    resources = list(string)
  })))
  default     = {}
  description = "Inline policies: policy name -> Allow statements (actions on resources). Grant what the role does, on what it does it to."
}
