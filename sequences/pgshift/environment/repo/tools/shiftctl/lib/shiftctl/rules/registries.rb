require "yaml"

module Shiftctl
  module Rules
    # The registry rules of `shiftctl verify`: feature flags (F1, ADR 0006) and audited tables (A1,
    # ADR 0005).
    module Registries
      RULES = %w[F1-flags A1-audited].freeze
      FLAG_RECEIVERS = ["Crateline::Flags", "::Crateline::Flags", "Flags"].freeze

      module_function

      def check(ctx) = flags(ctx) + audited(ctx)

      def flags(ctx)
        out = []
        file = ctx.path("config/flags.yml")
        entries = File.exist?(file) ? Array((YAML.safe_load(File.read(file)) || {})["flags"]) : []
        declared = {}
        entries.each_with_index do |entry, i|
          name = entry.is_a?(Hash) ? entry["name"].to_s : ""
          where = "config/flags.yml##{name.empty? ? "flags[#{i}]" : name}"
          %w[name owner description].each do |key|
            out << Finding.new("F1-flags", where, "no #{key}") if !entry.is_a?(Hash) || entry[key].to_s.strip.empty?
          end
          out << Finding.new("F1-flags", where, "declared twice") if declared.key?(name) && !name.empty?
          declared[name] = true
        end
        Dir[ctx.path("{app,lib,config}/**/*.rb")].sort.each do |path|
          result = Prism.parse_file(path)
          next unless result.errors.empty?

          FlagCalls.new.tap { |v| v.visit(result.value) }.found.each do |name, line|
            next if declared.key?(name)

            out << Finding.new("F1-flags", "#{ctx.relative(path)}:#{line}", "flag :#{name} is not declared in config/flags.yml")
          end
        end
        out
      end

      def audited(ctx)
        file = ctx.path("db/audited_tables.yml")
        return [Finding.new("A1-audited", "db/audited_tables.yml", "missing")] unless File.exist?(file)

        tables = (YAML.safe_load(File.read(file)) || {})["tables"] || {}
        triggers = audit_trigger_tables(ctx)
        tables.flat_map do |table, spec|
          by = spec.is_a?(Hash) ? spec["by"].to_s : spec.to_s
          where = "db/audited_tables.yml##{table}"
          case by
          when "trigger"
            triggers.include?(table) ? [] : [Finding.new("A1-audited", where, "audited by: trigger, but no migration creates its audit trigger")]
          when "app" then app_audited(ctx, table)
          else [Finding.new("A1-audited", where, "by: must be trigger or app, not #{by.empty? ? 'nothing' : by}")]
          end
        end
      end

      # Tables some migration gives the legacy audit trigger: create_audit_trigger(:t), or the SQL.
      def audit_trigger_tables(ctx)
        ctx.migrations.flat_map do |m|
          m.own_calls.flat_map do |call|
            if call.name == :create_audit_trigger
              [call.table]
            elsif call.name == :execute
              MigrationFile.literal(call.args[0]).to_s
                           .scan(/CREATE\s+TRIGGER\s+\w+\s+AFTER\s+INSERT\s+OR\s+UPDATE\s+OR\s+DELETE\s+ON\s+(\w+)[^;]*audit_record_change/i)
                           .flatten
            else []
            end
          end
        end.compact.uniq
      end

      def app_audited(ctx, table)
        singular = table.sub(/ies\z/, "y").sub(/s\z/, "")
        model = "app/models/#{singular}.rb"
        klass = singular.split("_").map(&:capitalize).join
        path = ctx.path(model)
        return [Finding.new("A1-audited", "db/audited_tables.yml##{table}", "audited by: app, but #{model} does not exist")] unless File.exist?(path)

        includes = IncludeCalls.new.tap { |v| v.visit(Prism.parse_file(path).value) }.found
        return [] if includes.include?("Auditable")

        [Finding.new("A1-audited", model, "#{table} is audited by: app, but #{klass} does not include Auditable")]
      end

      class FlagCalls < Prism::Visitor
        attr_reader :found

        def initialize
          super
          @found = []
        end

        def visit_call_node(node)
          if node.name == :enabled? && FLAG_RECEIVERS.include?(node.receiver&.slice)
            name = MigrationFile.literal(node.arguments&.arguments&.first)
            @found << [name, node.location.start_line] if name
          end
          super
        end
      end

      class IncludeCalls < Prism::Visitor
        attr_reader :found

        def initialize
          super
          @found = []
        end

        def visit_call_node(node)
          @found.concat(node.arguments.arguments.map(&:slice)) if node.name == :include && node.receiver.nil? && node.arguments
          super
        end
      end
    end
  end
end
