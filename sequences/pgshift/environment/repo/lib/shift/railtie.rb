require "rails/railtie"

module Shift
  # Hooks the migration framework into the app: `bin/rails shift:ledger` prints the ledger of the
  # migrations a release applied (shiftctl status prints the same without booting Rails).
  class Railtie < Rails::Railtie
    rake_tasks do
      namespace :shift do
        desc "Print the shift ledger (VERSION=<version> for one migration)"
        task ledger: :environment do
          scope = ENV["VERSION"] ? "WHERE version = #{ActiveRecord::Base.connection.quote(ENV['VERSION'])}" : ""
          rows = ActiveRecord::Base.connection.select_rows(
            "SELECT version, step, shift, phase, state, attempts, op, coalesce(error, '') FROM shift_ledger #{scope} ORDER BY version, step"
          )
          rows.each { |r| puts r.join("  ") }
        end
      end
    end
  end
end
