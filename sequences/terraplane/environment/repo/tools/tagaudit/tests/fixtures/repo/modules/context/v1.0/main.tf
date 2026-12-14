variable "env" {
  type = string
}

variable "service" {
  type = string
}

output "tags" {
  value = { env = var.env, service = var.service, owner = "team-x" }
}

output "name_prefix" {
  value = "tp-${var.env}-${var.service}"
}
