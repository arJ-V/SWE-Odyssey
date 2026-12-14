module Shiftctl
  module Explain
    # Postgres's table lock levels, weakest first, and which levels each one conflicts with (the table in
    # the Postgres manual, "Explicit Locking"). A query takes ACCESS SHARE on what it reads and ROW
    # EXCLUSIVE on what it writes, so a lock "blocks reads" when it conflicts with ACCESS SHARE and
    # "blocks writes" when it conflicts with ROW EXCLUSIVE. Lock requests queue: a step waiting for its
    # lock also holds up every later request that conflicts with it.
    module Locks
      LEVELS = ["ACCESS SHARE", "ROW SHARE", "ROW EXCLUSIVE", "SHARE UPDATE EXCLUSIVE", "SHARE",
                "SHARE ROW EXCLUSIVE", "EXCLUSIVE", "ACCESS EXCLUSIVE"].freeze
      AS, RS, RE, SUE, S, SRE, E, AE = LEVELS

      CONFLICTS = {
        AS => [AE],
        RS => [E, AE],
        RE => [S, SRE, E, AE],
        SUE => [SUE, S, SRE, E, AE],
        S => [RE, SUE, SRE, E, AE],
        SRE => [RE, SUE, S, SRE, E, AE],
        E => [RS, RE, SUE, S, SRE, E, AE],
        AE => LEVELS
      }.freeze

      module_function

      def valid?(level) = LEVELS.include?(level)
      def conflict?(a, b) = CONFLICTS.fetch(a).include?(b)

      # What ordinary traffic on the table waits for while the lock is held: "reads", "writes".
      def blocks(level)
        return [] unless valid?(level)

        [("reads" if conflict?(level, AS)), ("writes" if conflict?(level, RE))].compact
      end

      def strongest(levels)
        levels.select { |l| valid?(l) }.max_by { |l| LEVELS.index(l) }
      end
    end

    # One lock a step takes: the table (or a description when the text does not say), the level (nil
    # when shiftctl does not know the statement), and a note on what the step does while holding it.
    Lock = Struct.new(:table, :level, :note, :new_table) do
      def blocks = new_table ? [] : Locks.blocks(level)

      def blocks_text
        return "nobody (new)" if new_table
        return "?" unless level

        blocks.empty? ? "schema changes" : blocks.join(", ")
      end
    end

    # The lock each step takes, from the call and its arguments. A table made earlier in the same
    # migration is new: nothing else uses it yet, so its locks block nobody.
    module LockRules
      include Locks

      ADD_COLUMN_NOTE = "catalog only".freeze
      VOLATILE = Rules::Migrations::VOLATILE

      module_function

      def locks_for(step, created)
        table = step.table
        fresh = created.include?(table)
        locks = rule(step, table)
        locks = Sql.locks(step_sql(step)) if step.op == :execute
        locks.each { |l| l.new_table ||= created.include?(l.table) || (fresh && l.table == table) }
      end

      # Tables a step makes, so later steps on them block nobody.
      def created_by(step)
        case step.op
        when :create_table then [step.table].compact
        when :create_join_table then [join_table(step)]
        when :execute then Sql.created(step_sql(step))
        else []
        end
      end

      def step_sql(step) = MigrationFile.literal(step.args[0]).to_s

      def lock(table, level, note = nil) = Lock.new(table, level, note, false)

      def rule(step, table)
        case step.op
        when :create_table
          [Lock.new(table, Locks::AE, "new table", true)] + references(step).map { |t| lock(t, Locks::SRE, "foreign key to it") }
        when :create_join_table
          [Lock.new(join_table(step), Locks::AE, "new table", true)]
        when :drop_table, :drop_join_table
          [lock(table, Locks::AE, "and the tables its foreign keys reference")]
        when :rename_table, :remove_column, :remove_columns, :rename_column, :add_timestamps,
             :remove_timestamps, :remove_check_constraint
          [lock(table, Locks::AE, "catalog only")]
        when :change_table
          [lock(table, Locks::AE, "each statement in the block")]
        when :add_column
          [lock(table, Locks::AE, volatile_default?(step) ? "rewrites the table (volatile default)" : ADD_COLUMN_NOTE)]
        when :change_column
          [lock(table, Locks::AE, "rewrites the table and rebuilds its indexes")]
        when :change_column_null
          setting_not_null = MigrationFile.literal(step.args[2]) == "false"
          [lock(table, Locks::AE, setting_not_null ? "reads every row to check it" : "catalog only")]
        when :change_column_default
          [lock(table, Locks::AE, "catalog only; existing rows keep their value")]
        when :change_column_comment, :change_table_comment, :redact_in_audit
          [lock(table, Locks::SUE, "a comment")]
        when :add_index then add_index(step, table)
        when :remove_index
          concurrently?(step) ? [lock(table, Locks::SUE, "concurrently")] : [lock(table, Locks::AE)]
        when :rename_index
          [lock(table, Locks::SUE)]
        when :add_reference
          ref = [lock(table, Locks::AE, "adds the column")]
          ref << lock(table, concurrently?(step) ? Locks::SUE : Locks::S, "builds its index") unless MigrationFile.literal(step.kw(:index)) == "false"
          ref << lock(plural(step.column), Locks::SRE, "foreign key to it") if foreign_key?(step.kw(:foreign_key))
          ref
        when :remove_reference
          [lock(table, Locks::AE, "drops the column, its index and foreign key")]
        when :add_foreign_key
          to = MigrationFile.literal(step.args[1])
          note = validated?(step) ? "reads every row to validate" : "not validated (validate: false)"
          [lock(table, Locks::SRE, note), lock(to, Locks::SRE, "referenced")]
        when :remove_foreign_key
          [lock(table, Locks::AE), lock(MigrationFile.literal(step.args[1]), Locks::AE, "referenced")].reject { |l| l.table.nil? }
        when :add_check_constraint
          [lock(table, Locks::AE, validated?(step) ? "reads every row to validate" : "not validated (validate: false)")]
        when :add_index_concurrently
          [lock(table, Locks::SUE, "waits for transactions older than the build; no transaction")]
        when :sync_columns
          [lock(table, Locks::SRE, "creates two triggers")]
        when :drop_sync
          [lock(table, Locks::AE, "drops the triggers")]
        when :create_audit_trigger
          [lock(table, Locks::SRE, "creates a trigger")]
        when :backfill_in_batches
          batch = MigrationFile.literal(step.kw(:batch)) || "1000"
          [lock(table, Locks::RE, "row locks, #{batch} rows per transaction")]
        when :execute then []
        else
          [lock(table, nil, "not known to shiftctl")]
        end
      end

      def add_index(step, table)
        return [lock(table, Locks::SUE, "concurrently: waits for transactions older than the build")] if concurrently?(step)

        [lock(table, Locks::S, "for the whole build")]
      end

      def concurrently?(step) = MigrationFile.literal(step.kw(:algorithm)) == "concurrently"
      def validated?(step) = MigrationFile.literal(step.kw(:validate)) != "false"
      def foreign_key?(node) = node && MigrationFile.literal(node) != "false"

      def volatile_default?(step)
        default = step.kw(:default)
        default && !default.is_a?(Prism::StringNode) && default.slice.match?(VOLATILE)
      end

      # Tables a create_table block's references point at (`t.references :customer, foreign_key: true`).
      def references(step)
        return [] unless step.block

        found = []
        visit = lambda do |node|
          if node.is_a?(Prism::CallNode) && %i[references belongs_to].include?(node.name) && node.receiver
            args = node.arguments&.arguments || []
            hash = args.find { |a| a.is_a?(Prism::KeywordHashNode) }
            fk = hash&.elements&.find { |el| el.is_a?(Prism::AssocNode) && MigrationFile.literal(el.key) == "foreign_key" }
            if fk && foreign_key?(fk.value)
              to = fk.value.is_a?(Prism::HashNode) && fk.value.elements.find { |el| MigrationFile.literal(el.key) == "to_table" }
              found << (to ? MigrationFile.literal(to.value) : plural(MigrationFile.literal(args.first)))
            end
          end
          node.compact_child_nodes.each { |child| visit.call(child) }
        end
        visit.call(step.block)
        found.compact.uniq
      end

      def join_table(step)
        explicit = MigrationFile.literal(step.kw(:table_name))
        explicit || [MigrationFile.literal(step.args[0]), MigrationFile.literal(step.args[1])].compact.sort.join("_")
      end

      def plural(name)
        return nil unless name

        name.end_with?("y") ? "#{name[0...-1]}ies" : "#{name}s"
      end
    end
  end
end
