require "prism"
require_relative "plan"
require_relative "explain_locks"
require_relative "explain_sql"

module Shiftctl
  # `shiftctl plan --explain`: the release's migrations step by step, as Shift::SafeMigration numbers
  # them (ADR 0001: one step per schema statement or helper call), with the lock each step takes, on
  # which tables, what that lock blocks while it is held, and until when it is held.
  #
  #   shiftctl plan --explain [--applied V,... | --applied-file FILE]   the pending migrations, in
  #                                                                    release order (like `plan`)
  #   shiftctl plan --explain VERSION|FILE ...                         the migrations named
  #   shiftctl plan --explain --all                                    every migration in db/migrate/
  #   --format tsv                                                     one line per lock
  #
  # Everything here comes from the migration's text, read as data with Prism the way `lint` reads it:
  # no migration is loaded and no table is looked at. Which calls are steps comes from the tree's own
  # lib/shift/safe_migration.rb (STEP_METHODS) and lib/shift/helpers.rb (its public helpers), so a new
  # helper is numbered as soon as it exists; its lock reads "unknown" until LockRules knows it.
  module Explain
    # One step of a migration: what the migration calls, where, and what we know of it.
    Step = Struct.new(:number, :op, :line, :args, :kwargs, :block, :flags, :locks, keyword_init: true) do
      def table = MigrationFile.literal(args[0])
      def column = MigrationFile.literal(args[1])
      def kw(name) = kwargs[name.to_s]
      def kw_literal(name) = MigrationFile.literal(kwargs[name.to_s])

      def target
        case op
        when :add_column, :remove_column, :rename_column, :change_column, :change_column_null,
             :change_column_default, :change_column_comment
          [table, column].compact.join(".")
        when :add_index_concurrently then "#{table}.#{kw_literal(:name) || column}"
        when :sync_columns, :drop_sync then "#{table}.#{kw_literal(:from)}->#{kw_literal(:to)}"
        when :redact_in_audit then "#{table}.#{column}"
        when :execute then nil
        else table
        end
      end

      def label = [op, target].compact.join(" ")
      def strongest = Locks.strongest(locks.reject(&:new_table).filter_map(&:level))
    end

    # A write the migration makes outside its steps (a model's update_all, connection.execute): it gets
    # no ledger row and runs outside the lock policy's step bracket.
    Outside = Struct.new(:line, :code)

    Explanation = Struct.new(:migration, :steps, :outside, :transactional, :legacy, :entry) do
      def held_until = transactional ? "the migration commits" : "the step ends"
    end

    module_function

    def run(ctx, args)
      tsv = Args.take(args, "--format") == "tsv"
      everything = Args.flag(args, "--all")
      applied = Plan.applied_from(ctx, args) if args.include?("--applied") || args.include?("--applied-file") ||
                                                 args.any? { |a| a.start_with?("--applied=", "--applied-file=") }
      unknown = args.find { |a| a.start_with?("--") }
      raise Error, "plan --explain: unknown option #{unknown}" if unknown

      if everything || args.any?
        migrations = everything ? ctx.migrations : args.map { |n| find(ctx, n) }
        refusals = []
      else
        plan = Plan.compute(ctx, applied || ctx.applied_versions)
        migrations = plan.pending
        refusals = plan.refusals
      end
      args.clear
      catalog = Catalog.for(ctx)
      explanations = migrations.map { |m| explain(ctx, m, catalog) }
      tsv ? Render.tsv(explanations) : Render.text(explanations, catalog)
      refusals.each { |line| puts line }
      steps = explanations.sum { |e| e.steps.size }
      warn "plan --explain: #{explanations.size} migration(s), #{steps} step(s), #{refusals.size} refusal(s)"
      refusals.empty? ? 0 : 1
    end

    # A migration named by its path or by its version (all of it, or a prefix that only it has).
    def find(ctx, name)
      path = [name, ctx.path(name)].find { |p| File.file?(p) }
      if path
        path = File.expand_path(path)
        return ctx.migrations.find { |m| m.path == path } || MigrationFile.new(path, ctx.relative(path))
      end
      found = ctx.migrations.select { |m| m.version.to_s.start_with?(name) }
      raise Error, "plan --explain: no migration #{name} in db/migrate/" if found.empty?
      raise Error, "plan --explain: #{name} matches #{found.size} migrations; give more of the version" if found.size > 1

      found.first
    end

    def explain(ctx, migration, catalog)
      reader = Reader.new(migration.path, catalog).read
      created = []
      reader.steps.each do |step|
        step.locks = LockRules.locks_for(step, created)
        created.concat(LockRules.created_by(step))
      end
      Explanation.new(migration, reader.steps, reader.outside, !migration.ddl_transaction_disabled?,
                      ctx.legacy_versions.include?(migration.version), reader.entry)
    end

    # Which calls are steps, read from the tree's own framework. Falls back to the lists of the
    # framework's 2025 version when a file is missing or cannot be parsed.
    class Catalog
      DEFAULT_STEPS = %i[
        create_table drop_table rename_table change_table create_join_table drop_join_table
        add_column remove_column remove_columns rename_column change_column change_column_null
        change_column_default change_column_comment change_table_comment
        add_index remove_index rename_index add_reference remove_reference
        add_foreign_key remove_foreign_key add_check_constraint remove_check_constraint
        add_timestamps remove_timestamps execute
      ].freeze
      DEFAULT_HELPERS = %i[add_index_concurrently sync_columns drop_sync backfill_in_batches
                           create_audit_trigger redact_in_audit].freeze

      attr_reader :steps, :helpers, :sources

      def self.for(ctx)
        new(steps_path: ctx.path("lib/shift/safe_migration.rb"), helpers_path: ctx.path("lib/shift/helpers.rb"))
      end

      def initialize(steps_path: nil, helpers_path: nil)
        @sources = []
        @steps = read_steps(steps_path) || DEFAULT_STEPS
        @helpers = read_helpers(helpers_path) || DEFAULT_HELPERS
      end

      def step?(name) = steps.include?(name) || helpers.include?(name)

      private

      def parse(path)
        return nil unless path && File.file?(path)

        result = Prism.parse_file(path)
        result.errors.empty? ? result.value : nil
      end

      # The symbols of `STEP_METHODS = %i[...].freeze`.
      def read_steps(path)
        root = parse(path) or return nil
        node = Find.first(root) { |n| n.is_a?(Prism::ConstantWriteNode) && n.name == :STEP_METHODS }
        return nil unless node

        value = node.value
        value = value.receiver while value.is_a?(Prism::CallNode) && value.receiver
        return nil unless value.is_a?(Prism::ArrayNode)

        names = value.elements.filter_map { |el| el.unescaped.to_sym if el.is_a?(Prism::SymbolNode) }
        return nil if names.empty?

        @sources << path
        names
      end

      # The public instance methods of `module Helpers`: every `def` before a bare `private`.
      def read_helpers(path)
        root = parse(path) or return nil
        mod = Find.first(root) { |n| n.is_a?(Prism::ModuleNode) && n.constant_path.slice.end_with?("Helpers") }
        return nil unless mod&.body

        names = []
        mod.body.body.each do |node|
          break if node.is_a?(Prism::CallNode) && node.name == :private && node.receiver.nil? && node.arguments.nil?

          names << node.name if node.is_a?(Prism::DefNode) && node.receiver.nil?
        end
        return nil if names.empty?

        @sources << path
        names
      end
    end

    module Find
      module_function

      # The first node, depth first, for which the block is true.
      def first(node, &block)
        return node if block.call(node)

        node.compact_child_nodes.each do |child|
          found = first(child, &block)
          return found if found
        end
        nil
      end
    end

    # Walks the migration's `up` (or `change`) in source order and numbers its steps the way
    # SafeMigration does at run time: a step call is one step, whatever it does inside; a call to a
    # method of the migration itself is followed; a `down` block is skipped (a release runs up).
    class Reader
      LOOPS = %i[each each_with_index each_slice each_pair times upto downto step map flat_map
                 find_each find_in_batches in_batches].freeze
      WRITES = (Rules::Migrations::DATA + %i[execute exec_update exec_query]).freeze

      attr_reader :steps, :outside, :entry

      def initialize(path, catalog)
        @path = path
        @catalog = catalog
        @steps = []
        @outside = []
        @defs = {}
      end

      def read
        result = Prism.parse_file(@path)
        return self unless result.errors.empty?

        klass = Find.first(result.value) { |n| n.is_a?(Prism::ClassNode) }
        return self unless klass&.body

        @defs = klass.body.body.select { |n| n.is_a?(Prism::DefNode) && n.receiver.nil? }.to_h { |d| [d.name, d] }
        entry = @defs[:up] || @defs[:change]
        return self unless entry

        @entry = entry.name
        walk(entry.body, [], [entry.name])
        self
      end

      private

      def walk(node, flags, stack)
        case node
        when nil, Prism::DefNode then nil
        when Prism::CallNode then call(node, flags, stack)
        when Prism::IfNode, Prism::UnlessNode, Prism::CaseNode, Prism::RescueModifierNode
          children(node, flags | [:conditional], stack)
        when Prism::WhileNode, Prism::UntilNode, Prism::ForNode
          children(node, flags | [:repeated], stack)
        else
          children(node, flags, stack)
        end
      end

      def children(node, flags, stack)
        node.compact_child_nodes.each { |child| walk(child, flags, stack) }
      end

      def call(node, flags, stack)
        if node.receiver.nil? && @catalog.step?(node.name)
          @steps << build(node, flags)
          return
        end
        return if node.name == :down && node.receiver

        if node.receiver.nil? && @defs.key?(node.name) && !stack.include?(node.name)
          walk(node.arguments, flags, stack)
          walk(@defs[node.name].body, flags, stack + [node.name])
          return
        end
        if node.receiver && WRITES.include?(node.name)
          @outside << Outside.new(node.location.start_line, node.slice.lines.first.strip[0, 72])
        end
        inner = node.block && LOOPS.include?(node.name) ? flags | [:repeated] : flags
        walk(node.receiver, flags, stack)
        walk(node.arguments, flags, stack)
        walk(node.block, inner, stack)
      end

      def build(node, flags)
        args = node.arguments&.arguments || []
        kwargs = {}
        if args.last.is_a?(Prism::KeywordHashNode)
          args.last.elements.each do |el|
            kwargs[MigrationFile.literal(el.key).to_s] = el.value if el.is_a?(Prism::AssocNode)
          end
          args = args[0...-1]
        end
        Step.new(number: @steps.size + 1, op: node.name, line: node.location.start_line, args: args,
                 kwargs: kwargs, block: node.block, flags: flags, locks: [])
      end
    end

    # The text and tsv reports.
    module Render
      ROW = "  %4s  %-40s %-24s %-22s %-15s %s".freeze

      module_function

      def text(explanations, catalog, out: $stdout)
        if explanations.empty?
          out.puts "plan --explain: nothing to explain"
          return
        end
        explanations.each { |e| migration(e, out) }
        summary(explanations, out)
        out.puts "(steps as #{catalog.sources.map { |s| File.basename(s) }.join(' and ')} define them)" if catalog.sources.any?
      end

      def migration(e, out)
        m = e.migration
        out.puts "#{m.phase || '-'}  #{m.version}  #{m.shift || '-'}  #{m.rel}"
        out.puts "  legacy (before Shift::SafeMigration): no ledger rows and no lock policy" if e.legacy
        if m.parse_error
          out.puts "  cannot be parsed: #{m.parse_error}"
          return out.puts
        end
        if e.steps.empty?
          out.puts "  no steps#{' (no `up` or `change`)' unless e.entry}"
        else
          out.puts(e.transactional ? "  one transaction: each lock below is held until the migration commits" :
                                     "  disable_ddl_transaction!: each step commits on its own")
          out.puts format(ROW, "step", "op", "lock", "on", "blocks", "notes").rstrip
          e.steps.each { |step| step_lines(step, out) }
        end
        e.outside.each do |o|
          out.puts "  line #{o.line}: #{o.code}"
          out.puts "        not a step: no ledger row, and outside the lock policy's step bracket"
        end
        out.puts
      end

      def step_lines(step, out)
        flags = step.flags.map { |f| "(#{f})" }.join(" ")
        step.locks.each_with_index do |lock, i|
          head = i.zero? ? [step.number.to_s, step.label[0, 40]] : ["", ""]
          note = [lock.note, (flags if i.zero?)].compact.reject(&:empty?).join("; ")
          out.puts format(ROW, *head, lock.level || "unknown", lock.table.to_s[0, 22], lock.blocks_text, note).rstrip
        end
      end

      def summary(explanations, out)
        steps = explanations.flat_map(&:steps)
        exclusive = steps.count { |s| s.strongest == "ACCESS EXCLUSIVE" }
        writes = steps.count { |s| s.strongest && s.strongest != "ACCESS EXCLUSIVE" && Locks.blocks(s.strongest).include?("writes") }
        unknown = steps.count { |s| s.locks.any? { |l| l.level.nil? } }
        out.puts "#{steps.size} step(s) in #{explanations.size} migration(s)"
        if exclusive.positive?
          out.puts "  #{exclusive} take ACCESS EXCLUSIVE on a table already in use: such a step waits for every open " \
                   "transaction that has touched the table, and every later query on the table waits behind it"
        end
        out.puts "  #{writes} block writes but not reads while they hold their lock" if writes.positive?
        out.puts "  #{unknown} not known to shiftctl: read the migration" if unknown.positive?
      end

      def tsv(explanations, out: $stdout)
        explanations.each do |e|
          m = e.migration
          e.steps.each do |step|
            step.locks.each do |lock|
              out.puts [m.version, m.phase, m.shift, step.number, step.op, step.target, lock.table, lock.level || "unknown",
                        lock.new_table ? "new" : lock.blocks.join(","), e.held_until, step.line, step.flags.join(",")].join("\t")
            end
          end
        end
      end
    end
  end
end
