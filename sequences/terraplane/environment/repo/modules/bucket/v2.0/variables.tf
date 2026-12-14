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
  description = "What the bucket holds. The bucket is <name_prefix>-<purpose>-<account id>."
}

variable "versioning" {
  type        = bool
  default     = false
  description = "Keep previous versions of overwritten and deleted objects."
}

variable "expire_days" {
  type        = number
  default     = null
  description = "Delete objects this many days after they are written. Unset: objects are kept."
}

variable "force_destroy" {
  type        = bool
  default     = false
  description = "Allow destroying the bucket while it holds objects."
}
