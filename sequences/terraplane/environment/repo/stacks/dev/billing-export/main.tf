module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "files" {
  source      = "../../../modules/bucket/v2.0"
  context     = module.ctx
  purpose     = "files"
  expire_days = var.settings.files_expire_days
}

module "writer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "writer"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    exports = [
      {
        actions   = ["s3:PutObject"]
        resources = ["${module.files.arn}/*"]
      },
    ]
  }
}

output "files_bucket" {
  value = module.files.name
}

output "writer_role_arn" {
  value = module.writer.arn
}
