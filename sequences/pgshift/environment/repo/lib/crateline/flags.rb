require "yaml"

module Crateline
  # Feature flags (ADR 0006): declared in config/flags.yml, turned on per customer in feature_flags.
  module Flags
    class Undeclared < StandardError; end

    module_function

    def declared
      @declared ||= YAML.load_file(Rails.root.join("config/flags.yml")).fetch("flags").to_h { |f| [f.fetch("name"), f] }
    end

    def enabled?(name, customer)
      name = name.to_s
      raise Undeclared, "flag #{name} is not declared in config/flags.yml" unless declared.key?(name)
      return false unless customer

      FeatureFlag.where(name: name, customer_id: customer.id, enabled: true).exists?
    end

    # Turns a declared flag on or off for one customer (the staff console). One statement, so two staff
    # members toggling at once never collide on the unique (name, customer_id).
    def set!(name, customer, enabled)
      name = name.to_s
      raise Undeclared, "flag #{name} is not declared in config/flags.yml" unless declared.key?(name)

      FeatureFlag.upsert({ name: name, customer_id: customer.id, enabled: enabled ? true : false },
                         unique_by: %i[name customer_id], record_timestamps: true)
      enabled ? true : false
    end
  end
end
