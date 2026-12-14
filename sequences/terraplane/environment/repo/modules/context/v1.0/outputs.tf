output "env" {
  description = "The environment."
  value       = var.env
}

output "service" {
  description = "The service."
  value       = var.service
}

output "owner" {
  description = "The owning team, from catalog/services.yaml."
  value       = local.owner
}

output "tier" {
  description = "The service tier, from catalog/services.yaml."
  value       = local.tier
}

output "name_prefix" {
  description = "Prefix of every v2 resource name: tp-<env>-<service>."
  value       = "tp-${var.env}-${var.service}"
}

output "tags" {
  description = "Tags every resource of the stack carries: env, service and owner."
  value = {
    env     = var.env
    service = var.service
    owner   = local.owner
  }

  precondition {
    condition     = local.known_service
    error_message = "Service \"${var.service}\" is not in catalog/services.yaml."
  }

  precondition {
    condition     = local.known_env
    error_message = "Environment \"${var.env}\" is not in catalog/environments.yaml."
  }

  precondition {
    condition     = !local.known_service || local.listed
    error_message = "Environment \"${var.env}\" is not listed for ${var.service} in catalog/services.yaml."
  }
}
