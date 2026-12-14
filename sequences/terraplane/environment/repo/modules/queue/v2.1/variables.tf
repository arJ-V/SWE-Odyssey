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
  description = "What the queue carries. The queue is <name_prefix>-<purpose>."
}

variable "visibility_timeout" {
  type        = number
  default     = 30
  description = "Seconds a received message stays invisible to other consumers."
}

variable "retention_seconds" {
  type        = number
  default     = 345600
  description = "Seconds a message is kept (default 4 days)."
}

variable "dlq" {
  type = object({
    max_receive_count = optional(number, 3)
  })
  default     = {}
  description = "Dead-letter queue <queue>-dlq: messages move there after max_receive_count receives. null: no dead-letter queue."
}

variable "subscription" {
  type = object({
    topic_arn = string
  })
  default     = null
  description = "Subscribe the queue to an SNS topic (raw delivery), with a queue policy that lets the topic deliver."
}
