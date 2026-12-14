# The local stack (runbook docs/runbooks/local-stack.md). Processes are started by `bin/shiftctl up`
# with the environment config/processes.yml gives them; restart them to pick up a change.
Rails.application.configure do
  config.enable_reloading = false
  config.eager_load = false
  config.consider_all_requests_local = false
  config.server_timing = false
  config.cache_store = :null_store
  config.hosts.clear

  # Releases run their migrations themselves (`shiftctl release`), and a version keeps serving while
  # a newer one's migrations are pending or applied: a pending migration never stops a request.
  config.active_record.migration_error = false
  config.active_record.verbose_query_logs = false

  config.log_level = ENV.fetch("RAILS_LOG_LEVEL", "info")
  config.logger = ActiveSupport::TaggedLogging.logger($stdout) if ENV["RAILS_LOG_TO_STDOUT"].present?
  config.active_support.deprecation = :log
end
