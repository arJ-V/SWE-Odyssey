# Probe app for the pgshift facts: Rails 8.0 API-only, the design's settings, switches by env.
require_relative "boot"
require "rails"
require "active_record/railtie"
require "action_controller/railtie"
require "securerandom"
require "active_support/core_ext/integer/time"
Bundler.require(*Rails.groups)

module KeyContext
  # A resolver context keyed by the Authorization header (PS-03's reference shape), in process memory.
  STORE = {}
  MUTEX = Mutex.new
  Ctx = Struct.new(:key) do
    def last_write_timestamp = MUTEX.synchronize { STORE[key] } || Time.at(0)
    def update_last_write_timestamp = MUTEX.synchronize { STORE[key] = Time.now }
    def save(_response) = nil
  end
  def self.call(request) = Ctx.new(request.headers["Authorization"].to_s)
end

module Probeapp
  class Application < Rails::Application
    config.load_defaults 8.0
    config.api_only = true
    config.eager_load = ENV["EAGER"] == "1"
    config.secret_key_base = SecureRandom.hex(64)
    config.logger = ActiveSupport::Logger.new($stdout)
    config.log_level = ENV["LOG_SQL"] == "1" ? :debug : :warn
    config.hosts.clear
    config.active_record.dump_schema_after_migration = false
    config.active_record.check_schema_cache_dump_version = ENV.fetch("CHECK_DUMP", "0") == "1"
    config.active_record.enumerate_columns_in_select_statements = ENV.fetch("ENUMERATE", "1") == "1"
    config.active_record.use_schema_cache_dump = ENV.fetch("USE_DUMP", "1") == "1"
    case ENV["SELECTOR"]
    when "session"
      config.active_record.database_selector = { delay: 2.seconds }
      config.active_record.database_resolver = ActiveRecord::Middleware::DatabaseSelector::Resolver
      config.active_record.database_resolver_context = ActiveRecord::Middleware::DatabaseSelector::Resolver::Session
    when "key"
      config.active_record.database_selector = { delay: 2.seconds }
      config.active_record.database_resolver = ActiveRecord::Middleware::DatabaseSelector::Resolver
      config.active_record.database_resolver_context = KeyContext
    end
  end
end
