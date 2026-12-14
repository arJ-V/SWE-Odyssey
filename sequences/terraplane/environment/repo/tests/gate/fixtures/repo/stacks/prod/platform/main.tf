module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}
