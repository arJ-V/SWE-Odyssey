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
  description = "What the topic announces. The topic is <name_prefix>-<purpose> (<name_prefix>-<purpose>.fifo for a FIFO topic)."

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*$", var.purpose))
    error_message = "A purpose is lowercase words joined by hyphens, such as order-events."
  }
}

variable "display_name" {
  type        = string
  default     = ""
  description = "Display name (shown in e-mail and SMS deliveries)."
}

variable "data_class" {
  type        = string
  description = "What the messages hold: public, internal, confidential or restricted (policies/README.md, \"Data classes\"). Tagged as data-class; confidential and restricted topics are encrypted."

  validation {
    condition     = contains(["public", "internal", "confidential", "restricted"], var.data_class)
    error_message = "data_class is one of public, internal, confidential, restricted."
  }
}

variable "kms_key_id" {
  type        = string
  default     = null
  description = "KMS key (id, ARN or alias) the topic is encrypted with. Unset: SNS's AWS-managed key for a confidential topic, no encryption for a public or internal one. A restricted topic needs a customer-managed key."
}

variable "fifo" {
  type        = bool
  default     = false
  description = "A FIFO topic: ordered per message group, deduplicated, and deliverable only to FIFO queues (modules/fifo-queue)."
}

variable "content_based_deduplication" {
  type        = bool
  default     = false
  description = "FIFO topics only: deduplicate on a hash of the message body instead of a deduplication id the publisher sets."
}

variable "publishers" {
  type = map(object({
    service        = string
    source_arns    = list(string)
    source_account = optional(string)
  }))
  default     = {}
  description = "Services allowed to publish into the topic through the topic policy, by statement id: the service principal (s3.amazonaws.com, events.amazonaws.com, ...), the ARNs of the resources that publish (aws:SourceArn, wildcards allowed) and optionally the account they belong to. Roles of this account publish through their own IAM policies, not through this list."

  validation {
    condition     = alltrue([for sid in keys(var.publishers) : can(regex("^[A-Za-z0-9]+$", sid))])
    error_message = "Publisher keys are statement ids: letters and digits only, such as AssetUploads."
  }
}
