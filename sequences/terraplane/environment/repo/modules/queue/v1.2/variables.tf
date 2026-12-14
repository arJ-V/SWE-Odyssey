variable "name" {
  type        = string
  description = "Base name. The queue is <name>-<region>, its dead-letter queue <name>-dlq-<region>."
}

variable "tags" {
  type        = map(string)
  description = "Tags for both queues (module.ctx.tags)."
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

variable "dead_letter" {
  type        = bool
  default     = true
  description = "Create a dead-letter queue and send messages there after max_receive_count receives."
}

variable "max_receive_count" {
  type        = number
  default     = 5
  description = "Receives before a message moves to the dead-letter queue."
}

variable "subscribe" {
  type        = bool
  default     = false
  description = "Subscribe the queue to subscribe_topic_arn (a separate flag: the topic ARN may be unknown until the topic exists)."
}

variable "subscribe_topic_arn" {
  type        = string
  default     = null
  description = "SNS topic to subscribe the queue to (raw delivery), with a queue policy that lets it deliver."
}
