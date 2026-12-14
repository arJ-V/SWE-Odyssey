require "prism"

module Shiftctl
  # A migration file read as data with Prism (never loaded): its class, its declarations (shift,
  # phase, disable_ddl_transaction!) and every method call in it, with arguments and line numbers.
  class MigrationFile
    Call = Struct.new(:name, :receiver, :line, :args, :kwargs) do
      def table = MigrationFile.literal(args[0])
      def column = MigrationFile.literal(args[1])
    end

    attr_reader :path, :rel, :version, :class_name, :class_line, :superclass, :shift, :phase, :calls, :parse_error

    def initialize(path, rel)
      @path = path
      @rel = rel
      @version = File.basename(path)[/\A(\d+)_/, 1]
      @calls = []
      @class_line = 1
      result = Prism.parse_file(path)
      @parse_error = result.errors.first&.message
      Collector.new(self).visit(result.value)
      @shift = literal_arg(:shift)
      @phase = literal_arg(:phase)&.to_sym
    end

    def ddl_transaction_disabled? = calls.any? { |c| c.name == :disable_ddl_transaction! && c.receiver.nil? }
    def own_calls = calls.select { |c| c.receiver.nil? }
    def created_tables = own_calls.select { |c| c.name == :create_table }.filter_map(&:table)
    def where(line = class_line) = "#{rel}:#{line}"

    def found_class(node)
      return if @class_name

      @class_name = node.constant_path.slice
      @class_line = node.location.start_line
      @superclass = node.superclass&.slice
    end

    def found_call(node)
      args = node.arguments&.arguments || []
      kwargs = {}
      if args.last.is_a?(Prism::KeywordHashNode)
        args.last.elements.each do |el|
          kwargs[MigrationFile.literal(el.key).to_s] = el.value if el.is_a?(Prism::AssocNode)
        end
        args = args[0...-1]
      end
      @calls << Call.new(node.name, node.receiver&.slice, node.location.start_line, args, kwargs)
    end

    # A literal's value as a string (symbols, strings, heredocs, numbers); its source otherwise.
    def self.literal(node)
      case node
      when nil then nil
      when Prism::SymbolNode, Prism::StringNode then node.unescaped
      when Prism::InterpolatedStringNode
        node.parts.map { |part| part.is_a?(Prism::StringNode) ? part.unescaped : "{...}" }.join
      when Prism::IntegerNode then node.value.to_s
      else node.slice
      end
    end

    private

    def literal_arg(name)
      call = own_calls.find { |c| c.name == name }
      call && MigrationFile.literal(call.args[0])
    end

    class Collector < Prism::Visitor
      def initialize(file)
        super()
        @file = file
      end

      def visit_class_node(node)
        @file.found_class(node)
        super
      end

      def visit_call_node(node)
        @file.found_call(node)
        super
      end
    end
  end
end

module Shiftctl
  Finding = Struct.new(:rule, :where, :what) do
    def to_s = "FAIL #{rule}  #{where}: #{what}"
  end

  module Rules
    # The migration rules of `shiftctl lint` (ADR 0001), over every migration in db/migrate/ that is not
    # on tools/shiftctl/legacy_migrations.yml.
    module Migrations
      RULES = %w[S1-base S2-declare S3-index S4-ddl-transaction S5-rename S6-phase S7-rewrite].freeze
      BASE = "Shift::SafeMigration"
      SHIFT_ID = /\A\d{4}-[a-z0-9]+(?:-[a-z0-9]+)*\z/
      PHASES = %i[expand backfill contract].freeze

      DESTRUCTIVE = %i[remove_column remove_columns drop_table drop_join_table remove_index remove_reference
                       remove_foreign_key remove_check_constraint remove_timestamps drop_sync].freeze
      DATA = %i[update_all update_column update_columns delete_all destroy_all insert_all upsert_all
                backfill_in_batches].freeze
      SCHEMA = %i[create_table change_table create_join_table add_column change_column change_column_null
                  change_column_default add_index add_index_concurrently add_reference add_foreign_key
                  add_check_constraint add_timestamps rename_column rename_table rename_index sync_columns
                  create_audit_trigger].freeze
      VOLATILE = /\b(gen_random_uuid|uuid_generate_v[14]|random|clock_timestamp|timeofday|nextval)\s*\(/i
      SQL_DROP = /\bDROP\s+(TABLE|COLUMN|TRIGGER|FUNCTION|INDEX)\b/i
      SQL_DATA = /\A\s*(UPDATE|INSERT|DELETE)\b/i
      SQL_DDL = /\A\s*(CREATE|ALTER|DROP|COMMENT)\b/i

      module_function

      def check(ctx)
        legacy = ctx.legacy_versions
        ctx.migrations.reject { |m| legacy.include?(m.version) }.flat_map { |m| check_file(m) }
      end

      def check_file(m)
        if m.parse_error
          return [Finding.new("S1-base", m.where, "cannot be parsed (#{m.parse_error})")]
        end

        out = []
        if m.class_name.nil?
          out << Finding.new("S1-base", m.where, "no migration class")
        elsif ![BASE, "::#{BASE}"].include?(m.superclass)
          out << Finding.new("S1-base", m.where, "class #{m.class_name} inherits #{m.superclass || 'nothing'}, not #{BASE}")
        end
        out.concat(declarations(m))
        created = m.created_tables
        m.calls.each do |call|
          if call.receiver.nil?
            out.concat(index_rules(m, call, created))
            out.concat(rename_rules(m, call))
            out.concat(phase_rules(m, call))
            out.concat(rewrite_rules(m, call))
          elsif DATA.include?(call.name)
            out.concat(phase_rules(m, call))
          end
        end
        out
      end

      def declarations(m)
        out = []
        if m.shift.nil?
          out << Finding.new("S2-declare", m.where, "no shift declared (shift \"NNNN-slug\")")
        elsif m.shift !~ SHIFT_ID
          out << Finding.new("S2-declare", m.where, "shift \"#{m.shift}\" is not NNNN-slug")
        end
        if m.phase.nil?
          out << Finding.new("S2-declare", m.where, "no phase declared (expand, backfill or contract)")
        elsif !PHASES.include?(m.phase)
          out << Finding.new("S2-declare", m.where, "phase :#{m.phase} is not expand, backfill or contract")
        end
        out
      end

      def concurrent?(call)
        return true if call.name == :add_index_concurrently
        return MigrationFile.literal(call.kwargs["algorithm"]) == "concurrently" if %i[add_index remove_index].include?(call.name)

        call.name == :execute && MigrationFile.literal(call.args[0]).to_s.match?(/\bCONCURRENTLY\b/i)
      end

      def index_rules(m, call, created)
        out = []
        if call.name == :add_index && !created.include?(call.table) && !concurrent?(call)
          out << Finding.new("S3-index", m.where(call.line), "add_index on existing table #{call.table} without algorithm: :concurrently")
        end
        if concurrent?(call) && !m.ddl_transaction_disabled?
          out << Finding.new("S4-ddl-transaction", m.where(call.line), "concurrent index in a migration that runs in a transaction")
        end
        out
      end

      def rename_rules(m, call)
        case call.name
        when :rename_column then [Finding.new("S5-rename", m.where(call.line), "rename_column on #{call.table}.#{call.column}")]
        when :rename_table then [Finding.new("S5-rename", m.where(call.line), "rename_table on #{call.table}")]
        else []
        end
      end

      def sql_of(call) = call.name == :execute ? MigrationFile.literal(call.args[0]).to_s : ""

      def phase_rules(m, call)
        return [] unless PHASES.include?(m.phase)

        sql = sql_of(call)
        out = []
        destructive = DESTRUCTIVE.include?(call.name) ? call.name.to_s : (sql[SQL_DROP] && "execute #{sql[SQL_DROP]}")
        if destructive && m.phase != :contract
          out << Finding.new("S6-phase", m.where(call.line), "#{destructive} in phase :#{m.phase}")
        end
        data = DATA.include?(call.name) ? call.name.to_s : (sql.match?(SQL_DATA) && "execute #{sql[SQL_DATA].strip}")
        if data && m.phase != :backfill
          out << Finding.new("S6-phase", m.where(call.line), "data change (#{data}) outside phase :backfill")
        end
        schema = SCHEMA.include?(call.name) ? call.name.to_s : (sql.match?(SQL_DDL) && !destructive && "execute #{sql[SQL_DDL].strip}")
        if schema && m.phase == :backfill
          out << Finding.new("S6-phase", m.where(call.line), "schema change (#{schema}) in phase :backfill")
        end
        out
      end

      def rewrite_rules(m, call)
        case call.name
        when :add_column
          default = call.kwargs["default"]
          return [] unless default.is_a?(Prism::LambdaNode) || (default.is_a?(Prism::CallNode) && %i[proc lambda].include?(default.name))

          fn = default.slice[VOLATILE, 1]
          return [] unless fn

          [Finding.new("S7-rewrite", m.where(call.line), "add_column #{call.table}.#{call.column} with a volatile default (#{fn}())")]
        when :change_column
          [Finding.new("S7-rewrite", m.where(call.line), "change_column on #{call.table}.#{call.column} rewrites the table")]
        else []
        end
      end
    end
  end
end
