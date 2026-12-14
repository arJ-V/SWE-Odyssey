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
  description = "What the table holds. The table is <name_prefix>-<purpose>."
}

variable "hash_key" {
  type = object({
    name = string
    type = string
  })
  description = "Partition key: attribute name and type (S, N or B)."
}

variable "range_key" {
  type = object({
    name = string
    type = string
  })
  default     = null
  description = "Sort key, if the table has one."
}
