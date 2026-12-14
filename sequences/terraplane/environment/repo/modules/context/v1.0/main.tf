# Catalog lookup for a stack. Every stack calls this module first, as module "ctx", with the env and
# service planectl passes in; v2 modules take the result as their `context` input and v1 modules
# take its `tags`. The catalog files are read from the repository root; a service or environment
# the catalog does not list fails the plan (see the preconditions in outputs.tf).

locals {
  services     = yamldecode(file("${path.module}/../../../catalog/services.yaml")).services
  environments = yamldecode(file("${path.module}/../../../catalog/environments.yaml")).environments

  known_service = contains(keys(local.services), var.service)
  known_env     = contains([for e in local.environments : e.name], var.env)
  entry         = try(local.services[var.service], null)
  owner         = try(local.entry.owner, "")
  tier          = try(local.entry.tier, null)
  listed        = contains(try(local.entry.environments, []), var.env)
}
