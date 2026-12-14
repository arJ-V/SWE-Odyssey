terraform {
  required_version = "1.8.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "5.82.2"
    }
  }

  # planectl writes the backend configuration (state bucket, key and lock table): see
  # docs/adr/0004-state-layout.md.
  backend "s3" {}
}

provider "aws" {
  region            = "us-east-1"
  s3_use_path_style = true
}

variable "env" {
  type        = string
  description = "Environment of this stack (stack.yaml; planectl passes it)."
}

variable "service" {
  type        = string
  description = "Service of this stack (stack.yaml; planectl passes it)."
}

variable "settings" {
  type        = any
  default     = {}
  description = "Environment-specific values: the settings map in stack.yaml (planectl passes it)."
}
