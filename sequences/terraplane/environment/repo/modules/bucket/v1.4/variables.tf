variable "name" {
  type        = string
  description = "Base name. The bucket is <name>-<account id>."
}

variable "tags" {
  type        = map(string)
  description = "Tags for the bucket (module.ctx.tags)."
}

variable "versioning" {
  type        = bool
  default     = false
  description = "Keep previous versions of overwritten and deleted objects."
}

variable "expire_days" {
  type        = number
  default     = null
  description = "Delete objects this many days after they are written. Unset: keep them."
}
