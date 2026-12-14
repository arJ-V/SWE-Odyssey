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
  description = "What the parameter holds. The parameter is /tp/<env>/<service>/<purpose>; a purpose may have levels (limits/max-items)."

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*)*$", var.purpose))
    error_message = "A purpose is lowercase words joined by hyphens, with levels separated by /, such as ledger-table (policies/ssm.rego, SSM-NAME-001)."
  }
}

variable "value" {
  type        = string
  description = "The value. The stack sets it on every apply: a value that changes belongs in the stack's settings (or comes from another module's output), not in a manual write."

  validation {
    condition     = length(var.value) > 0
    error_message = "SSM does not store an empty value."
  }
}

variable "description" {
  type        = string
  default     = ""
  description = "Parameter description: what reads the value."
}

variable "data_class" {
  type        = string
  description = "What the value is: public, internal, confidential or restricted (policies/README.md, \"Data classes\"). Tagged as data-class; confidential and restricted values are SecureString."

  validation {
    condition     = contains(["public", "internal", "confidential", "restricted"], var.data_class)
    error_message = "data_class is one of public, internal, confidential, restricted."
  }
}

variable "type" {
  type        = string
  default     = "String"
  description = "String or StringList (comma-separated) for a public or internal value. Ignored for confidential and restricted values, which are always SecureString."

  validation {
    condition     = contains(["String", "StringList", "SecureString"], var.type)
    error_message = "type is String, StringList or SecureString."
  }
}

variable "kms_key_id" {
  type        = string
  default     = null
  description = "KMS key (id, ARN or alias) a SecureString value is encrypted with. Unset: SSM's AWS-managed key, which is enough for confidential values; restricted values need a customer-managed key."
}

variable "tier" {
  type        = string
  default     = "Standard"
  description = "Standard (up to 4 KB, no charge) or Advanced (up to 8 KB, charged per parameter and month)."

  validation {
    condition     = contains(["Standard", "Advanced"], var.tier)
    error_message = "tier is Standard or Advanced; Intelligent-Tiering would let SSM change it behind the stack."
  }
}

variable "allowed_pattern" {
  type        = string
  default     = null
  description = "A regular expression SSM checks every write against, including writes from outside the stack. The module also checks the stack's value before planning."
}
