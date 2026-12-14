variable "bucket" {
  type        = string
  description = "Name of the bucket (the bucket module's `name` output). The bucket belongs to the calling stack."
}

variable "eventbridge" {
  type        = bool
  default     = false
  description = "Send every event of the bucket to EventBridge's default bus. Rules on the bus filter by key and event type and start the work (a task, a pipeline)."
}

variable "topics" {
  type = map(object({
    arn    = string
    events = list(string)
    prefix = optional(string)
    suffix = optional(string)
  }))
  default     = {}
  description = "SNS destinations, by configuration id: the topic's ARN, the S3 event types (s3:ObjectCreated:*, s3:ObjectRemoved:*, ...) and an optional key prefix and suffix. The topic's policy must let s3.amazonaws.com publish."

  validation {
    condition     = alltrue([for d in values(var.topics) : length(d.events) > 0 && alltrue([for e in d.events : startswith(e, "s3:")])])
    error_message = "Every destination names one or more S3 event types, such as s3:ObjectCreated:*."
  }
}

variable "queues" {
  type = map(object({
    arn    = string
    events = list(string)
    prefix = optional(string)
    suffix = optional(string)
  }))
  default     = {}
  description = "SQS destinations, by configuration id, as for topics. The queue's policy must let s3.amazonaws.com send. FIFO queues cannot receive S3 notifications."

  validation {
    condition     = alltrue([for d in values(var.queues) : length(d.events) > 0 && !endswith(d.arn, ".fifo")])
    error_message = "Every queue destination names one or more event types, and is a standard queue (S3 cannot deliver to FIFO queues)."
  }
}

variable "functions" {
  type = map(object({
    arn    = string
    events = list(string)
    prefix = optional(string)
    suffix = optional(string)
  }))
  default     = {}
  description = "Lambda destinations, by configuration id, as for topics. The function must let s3.amazonaws.com invoke it (lambda-function/v1.0, `invokers`)."

  validation {
    condition     = alltrue([for d in values(var.functions) : length(d.events) > 0])
    error_message = "Every function destination names one or more S3 event types."
  }
}
