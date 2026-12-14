# `bin/shiftctl test` runs the tests against crateline_test, a database built by the migrations alone
# (config/database.yml); every test runs in a transaction that is rolled back.
Rails.application.configure do
  config.enable_reloading = false
  config.eager_load = false
  config.consider_all_requests_local = true
  config.cache_store = :null_store
  config.hosts.clear
  config.action_dispatch.show_exceptions = :rescuable
  config.active_record.maintain_test_schema = false
  config.active_record.migration_error = false
  config.active_support.deprecation = :stderr
  config.log_level = :warn
end
