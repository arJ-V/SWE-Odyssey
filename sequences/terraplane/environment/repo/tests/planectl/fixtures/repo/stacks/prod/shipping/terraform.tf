terraform {
  required_version = "1.8.5"

  backend "s3" {}
}

provider "aws" {
  region = "us-east-1"
}

variable "env" {
  type = string
}

variable "service" {
  type = string
}

variable "settings" {
  type    = any
  default = {}
}

provider "aws" {
  alias  = "west"
  region = "us-west-2"
}
