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
  description = "What the topic announces. The topic is <name_prefix>-<purpose>."
}

variable "display_name" {
  type        = string
  default     = ""
  description = "Display name (shown in e-mail and SMS deliveries)."
}
