variable "name" {
  type        = string
  description = "Topic name."
}

variable "tags" {
  type        = map(string)
  description = "Tags for the topic (module.ctx.tags)."
}

variable "display_name" {
  type        = string
  default     = ""
  description = "Display name (shown in e-mail and SMS deliveries)."
}
