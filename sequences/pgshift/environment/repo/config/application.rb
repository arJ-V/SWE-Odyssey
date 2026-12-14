require_relative "boot"

require "rails"
require "active_model/railtie"
require "active_record/railtie"
require "action_controller/railtie"
require_relative "../lib/shift/railtie"

Bundler.require(*Rails.groups)

module Crateline
  class Application < Rails::Application
    config.load_defaults 8.0
    config.api_only = true
    config.time_zone = "UTC"
    config.autoload_lib(ignore: %w[tasks shift/railtie.rb])
    config.secret_key_base = ENV.fetch("SECRET_KEY_BASE", "crateline-development-only")

    # Releases (ADR 0003). Web and worker boot from the schema cache dump the release ships
    # (db/schema_cache.yml, `shiftctl schema-cache`). Boot time: the dump ships with the release, so
    # it is used as it is, without asking the database for its schema version.
    config.active_record.check_schema_cache_dump_version = false
    # Queries name the dump's columns, so a column a release adds changes no running query's result.
    config.active_record.enumerate_columns_in_select_statements = true
    # No db/schema.rb: the database's schema is its migrations; the dump above is what boots.
    config.active_record.dump_schema_after_migration = false

    # Month-end statements go to the print vendor, which takes 20 statements a second (ADR 0007).
    config.x.statements.pace = 0.05
  end
end
