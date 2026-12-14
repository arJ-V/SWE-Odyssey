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
  description = "What the queue carries. The queue is <name_prefix>-<purpose>.fifo and its dead-letter queue <name_prefix>-<purpose>-dlq.fifo."

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*$", var.purpose)) && length(var.purpose) <= 40
    error_message = "A purpose is lowercase words joined by hyphens, at most 40 characters (a queue name, with the prefix and -dlq.fifo, is at most 80)."
  }
}

variable "visibility_timeout" {
  type        = number
  default     = 30
  description = "Seconds a received message stays invisible to other consumers. In a FIFO queue it also holds back the rest of the message's group, so keep it close to the consumer's real processing time."

  validation {
    condition     = var.visibility_timeout >= 0 && var.visibility_timeout <= 43200
    error_message = "visibility_timeout is 0 to 43200 seconds."
  }
}

variable "retention_seconds" {
  type        = number
  default     = 345600
  description = "Seconds a message is kept (default 4 days, at most 14)."

  validation {
    condition     = var.retention_seconds >= 60 && var.retention_seconds <= 1209600
    error_message = "retention_seconds is 60 to 1209600 seconds."
  }
}

variable "receive_wait_seconds" {
  type        = number
  default     = 20
  description = "Long polling: seconds a receive waits for a message before it returns empty."

  validation {
    condition     = var.receive_wait_seconds >= 0 && var.receive_wait_seconds <= 20
    error_message = "receive_wait_seconds is 0 to 20 seconds."
  }
}

variable "max_receive_count" {
  type        = number
  default     = 3
  description = "Receives after which a message moves to the dead-letter queue (and stops holding back its group)."

  validation {
    condition     = var.max_receive_count >= 1 && var.max_receive_count <= 1000
    error_message = "max_receive_count is 1 to 1000."
  }
}

variable "content_based_deduplication" {
  type        = bool
  default     = false
  description = "Deduplicate on a hash of the message body. Unset: every sender passes a MessageDeduplicationId."
}

variable "throughput" {
  type        = string
  default     = "per-queue"
  description = "per-queue: deduplication and the throughput limit apply to the whole queue. per-group: they apply per message group (high-throughput FIFO), for queues with many independent groups."

  validation {
    condition     = contains(["per-queue", "per-group"], var.throughput)
    error_message = "throughput is per-queue or per-group."
  }
}

variable "subscription" {
  type = object({
    topic_arn = string
    raw       = optional(bool, true)
  })
  default     = null
  description = "Subscribe the queue to a FIFO SNS topic, with a queue policy that lets the topic deliver. raw: deliver the message body only (default), not SNS's envelope."
}
