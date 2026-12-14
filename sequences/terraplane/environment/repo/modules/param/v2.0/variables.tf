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
  description = "What the parameter holds. The parameter is /tp/<env>/<service>/<purpose>."
}

variable "initial_value" {
  type        = string
  default     = "unset"
  description = "Value when the parameter is created. Later values belong to whoever writes the parameter, not to the stack."
}

variable "description" {
  type        = string
  default     = ""
  description = "Parameter description."
}
