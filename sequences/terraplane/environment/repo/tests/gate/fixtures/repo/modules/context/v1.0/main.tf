variable "env" {
  type = string
}

variable "service" {
  type = string
}

output "tags" {
  value = { env = var.env, service = var.service }
}
