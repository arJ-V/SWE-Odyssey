module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "logs" {
  source     = "../../../modules/bucket/v2.0"
  context    = module.ctx
  purpose    = "logs"
  versioning = true
}

module "writer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "writer"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    archive = [
      {
        actions   = ["s3:PutObject"]
        resources = ["${module.logs.arn}/*"]
      },
    ]
  }
}

output "logs_bucket" {
  value = module.logs.name
}

output "writer_role_arn" {
  value = module.writer.arn
}
