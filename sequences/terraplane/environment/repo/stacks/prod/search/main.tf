module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "reindex" {
  source             = "../../../modules/queue/v1.2"
  name               = "tp-search-reindex"
  tags               = module.ctx.tags
  visibility_timeout = 300
  dead_letter        = false
}

module "snapshots" {
  source      = "../../../modules/bucket/v1.4"
  name        = "tp-search-snapshots"
  tags        = module.ctx.tags
  versioning  = true
  expire_days = 90
}

output "reindex_queue_url" {
  value = module.reindex.url
}

output "snapshots_bucket" {
  value = module.snapshots.name
}
