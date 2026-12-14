variable "context" {
  type = object({
    env         = string
    service     = string
    name_prefix = string
    tags        = map(string)
  })
  description = "The stack's context: pass module.ctx (modules/context/v1.0). Names and tags come from it."
}

variable "path" {
  type        = string
  description = "The tree's path under the service: the parameters are /tp/<env>/<service>/<path>/<key>. One or more levels, such as config or limits/checkout."

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*)*$", var.path))
    error_message = "A path is lowercase words joined by hyphens, with levels separated by /, and no leading or trailing / (policies/ssm.rego, SSM-NAME-001)."
  }
}

variable "values" {
  type        = map(string)
  description = "The tree: key -> value. Keys are lowercase words joined by hyphens (the last part of each parameter's name); values are not empty. A key may name a level below the path (limits/max-items)."

  validation {
    condition     = length(var.values) > 0 && length(var.values) <= 100
    error_message = "A tree holds 1 to 100 parameters (GetParametersByPath returns at most 10 a page; past a few pages a reader's start-up waits on SSM's rate limit)."
  }

  validation {
    condition     = alltrue([for key in keys(var.values) : can(regex("^[a-z0-9]+(-[a-z0-9]+)*(/[a-z0-9]+(-[a-z0-9]+)*)*$", key))])
    error_message = "Keys are lowercase words joined by hyphens, such as ledger-table."
  }

  validation {
    condition     = alltrue([for value in values(var.values) : length(value) > 0])
    error_message = "SSM does not store an empty value: leave the key out instead."
  }
}

variable "description" {
  type        = string
  default     = ""
  description = "What reads the tree. Each parameter's description is this text and its key."
}

variable "data_class" {
  type        = string
  description = "What the values are: public, internal, confidential or restricted (policies/README.md, \"Data classes\"). Every parameter is tagged with it; confidential and restricted trees are SecureString."

  validation {
    condition     = contains(["public", "internal", "confidential", "restricted"], var.data_class)
    error_message = "data_class is one of public, internal, confidential, restricted."
  }
}

variable "kms_key_id" {
  type        = string
  default     = null
  description = "KMS key a confidential or restricted tree is encrypted with. Unset: SSM's AWS-managed key (confidential only)."
}
