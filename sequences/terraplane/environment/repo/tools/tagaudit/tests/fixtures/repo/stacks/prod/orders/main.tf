module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "orders" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "orders"
}

module "placed" {
  source     = "../../../modules/topic/v2.1"
  context    = module.ctx
  purpose    = "placed"
  data_class = var.settings.placed_class
}

module "limits" {
  source  = "../../../modules/param/v3.0"
  context = module.ctx
  path    = "limits"
}
