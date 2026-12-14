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
  description = "What the function does. The function is <name_prefix>-<purpose>, its role <name_prefix>-<purpose>-exec."

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*$", var.purpose)) && length(var.purpose) <= 30
    error_message = "A purpose is lowercase words joined by hyphens, at most 30 characters (the role name, with the prefix and -exec, is at most 64)."
  }
}

variable "description" {
  type        = string
  default     = ""
  description = "Function description."
}

variable "package" {
  type = object({
    bucket  = string
    key     = string
    version = string
  })
  description = "The code: the bucket and key of the zip the service's build uploaded, and the object version to run. A new version is a settings change, planned and applied like any other."
}

variable "handler" {
  type        = string
  description = "Entry point, such as app.handler (Python) or index.handler (Node.js)."
}

variable "runtime" {
  type        = string
  description = "Runtime, such as python3.12 or nodejs20.x."

  validation {
    condition     = can(regex("^(python3\\.(1[1-9])|nodejs(2[0-9])\\.x|java(2[1-9])|provided\\.al2023)$", var.runtime))
    error_message = "runtime is a supported runtime the house builds for: python3.11 and later, nodejs20.x and later, java21 and later, provided.al2023."
  }
}

variable "architecture" {
  type        = string
  default     = "arm64"
  description = "arm64 (the default: cheaper per millisecond) or x86_64, as the package was built."

  validation {
    condition     = contains(["arm64", "x86_64"], var.architecture)
    error_message = "architecture is arm64 or x86_64."
  }
}

variable "memory_mb" {
  type        = number
  default     = 256
  description = "Memory in MB (128 to 10240); CPU is allotted in proportion."

  validation {
    condition     = var.memory_mb >= 128 && var.memory_mb <= 10240
    error_message = "memory_mb is 128 to 10240."
  }
}

variable "timeout_seconds" {
  type        = number
  default     = 30
  description = "Seconds an invocation may run (1 to 900). A queue consumer's must be well below the queue's visibility timeout."

  validation {
    condition     = var.timeout_seconds >= 1 && var.timeout_seconds <= 900
    error_message = "timeout_seconds is 1 to 900."
  }
}

variable "reserved_concurrency" {
  type        = number
  default     = -1
  description = "Concurrent executions reserved for the function, which are also its ceiling. -1: none reserved, no ceiling but the account's. 0 stops every invocation."
}

variable "environment" {
  type        = map(string)
  default     = {}
  description = "Environment variables: names of the resources the function uses, not secrets (a secret belongs in a SecureString parameter the function reads)."
}

variable "kms_key_arn" {
  type        = string
  default     = null
  description = "Customer-managed key the environment variables are encrypted with. Unset: Lambda's AWS-managed key."
}

variable "log_retention_days" {
  type        = number
  default     = 30
  description = "Days the function's log group keeps events."

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days is one of the values CloudWatch Logs accepts (1, 3, 5, 7, 14, 30, 60, 90, ... 3653); a log group without retention keeps events forever."
  }
}

variable "dead_letter_arn" {
  type        = string
  default     = null
  description = "SQS queue or SNS topic that receives the event of an asynchronous invocation that failed every retry. Not used for queue sources: a queue's own redrive policy handles those."
}

variable "policies" {
  type = map(list(object({
    actions   = list(string)
    resources = list(string)
  })))
  default     = {}
  description = "Inline policies of the execution role: policy name -> Allow statements (actions on resources), as in role/v2.0. Grant what the function does, on what it does it to."
}

variable "invokers" {
  type = map(object({
    service    = string
    source_arn = string
  }))
  default     = {}
  description = "Services allowed to invoke the function, by statement id: the service principal (s3.amazonaws.com, events.amazonaws.com, sns.amazonaws.com) and the ARN of the bucket, rule or topic that invokes it. Invocations are also limited to this account."
}

variable "queues" {
  type = map(object({
    arn                  = string
    batch_size           = optional(number, 10)
    batch_window_seconds = optional(number, 0)
    max_concurrency      = optional(number)
  }))
  default     = {}
  description = "SQS queues the function consumes, by name: the queue's ARN, messages per batch, seconds to wait for a fuller batch, and how many concurrent invocations the queue may drive (2 to 1000; unset: no limit but reserved_concurrency). Failed messages are reported per item, so one bad message does not return its whole batch."
}
