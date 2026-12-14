require "json"
require "time"

module Shiftctl
  # The audit trail (ADR 0005), read on the primary:
  #
  #   shiftctl audit TABLE ID [--column COL] [--since TIME] [--until TIME] [--limit N] [--state] [--wide]
  #       one row's events, oldest first; --column keeps the events that name COL; --state prints the
  #       row as its events build it (an insert, then each update's columns on top)
  #   shiftctl audit --actor ACTOR [--table TABLE] [--since TIME] [--until TIME] [--limit N]
  #       what one actor changed, newest first (key:<id>, job:<class>, shift:<shift id>; a trailing *
  #       matches a prefix, as in --actor 'job:*')
  #   --format tsv | json                one event per line
  #
  # TIME is ISO 8601 or a span back from now: 90m, 36h, 7d.
  module Audit
    TABLE = "audit.audit_events".freeze
    NAME = /\A[a-z_][a-z0-9_]*\z/
    COLUMNS = "id, subject_table, subject_id, action, coalesce(actor, ''), " \
              "to_char(occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), changed::text".freeze
    Event = Struct.new(:id, :subject_table, :subject_id, :action, :actor, :occurred_at, :changed) do
      def self.from_row(row)
        id, table, subject, action, actor, at, changed = row
        new(id.to_i, table, subject.to_i, action, actor.empty? ? nil : actor, at, JSON.parse(changed.to_s.empty? ? "{}" : changed))
      end

      def to_h = { id:, subject_table:, subject_id:, action:, actor:, occurred_at:, changed: }
    end

    module_function

    def run(ctx, args)
      format_name = Args.take(args, "--format", "text")
      raise Error, "audit: --format text, tsv or json" unless %w[text tsv json].include?(format_name)

      filters = {
        since: Args.take(args, "--since")&.then { |t| parse_time(t) },
        until: Args.take(args, "--until")&.then { |t| parse_time(t) },
        limit: Integer(Args.take(args, "--limit", "200")),
        column: Args.take(args, "--column")&.then { |c| name!(c, "column") },
        actor: Args.take(args, "--actor"),
        table: Args.take(args, "--table")&.then { |t| name!(t, "table") }
      }
      state = Args.flag(args, "--state")
      wide = Args.flag(args, "--wide")
      if filters[:actor]
        raise Error, "audit: --actor takes no TABLE ID (use --table)" if args.any?

        events = by_actor(ctx, filters)
        return print_events(events, format_name, wide:, title: "audit: actor #{filters[:actor]}")
      end
      table, id = args.shift(2)
      raise Error, "audit TABLE ID | audit --actor ACTOR" unless table && id
      raise Error, "audit: unknown argument #{args.first}" if args.any?

      name!(table, "table")
      raise Error, "audit: ID must be a number, not #{id}" unless id.match?(/\A\d+\z/)

      events = for_subject(ctx, table, Integer(id), filters)
      return print_state(table, id, events) if state

      print_events(events, format_name, wide:, title: "audit: #{table} #{id}")
    end

    def name!(value, what)
      raise Error, "audit: #{value.inspect} is not a #{what} name" unless value.match?(NAME)

      value
    end

    # ISO 8601, or a span back from now (90m, 36h, 7d).
    def parse_time(text, now: Time.now.utc)
      if (m = text.match(/\A(\d+)([mhd])\z/))
        return now - (m[1].to_i * { "m" => 60, "h" => 3600, "d" => 86_400 }.fetch(m[2]))
      end

      Time.iso8601(text.include?("T") || text.length > 10 ? text : "#{text}T00:00:00Z").utc
    rescue ArgumentError
      raise Error, "audit: #{text.inspect} is not a time (ISO 8601, or 90m, 36h, 7d)"
    end

    def quote(value) = "'#{value.to_s.gsub("'", "''")}'"
    def stamp(time) = quote(time.utc.strftime("%Y-%m-%d %H:%M:%S+00"))

    def conditions(filters)
      where = []
      where << "occurred_at >= #{stamp(filters[:since])}" if filters[:since]
      where << "occurred_at < #{stamp(filters[:until])}" if filters[:until]
      where << "changed ? #{quote(filters[:column])}" if filters[:column]
      where << "subject_table = #{quote(filters[:table])}" if filters[:table]
      if (actor = filters[:actor])
        where << (actor.end_with?("*") ? "actor LIKE #{quote("#{actor.chomp('*').gsub(/[\\%_]/) { |c| "\\#{c}" }}%")}" : "actor = #{quote(actor)}")
      end
      where
    end

    def for_subject(ctx, table, id, filters)
      where = ["subject_table = #{quote(table)}", "subject_id = #{id}"] + conditions(filters)
      sql = "SELECT #{COLUMNS} FROM #{TABLE} WHERE #{where.join(' AND ')} ORDER BY id LIMIT #{filters[:limit]}"
      ctx.query(sql).map { |row| Event.from_row(row) }
    end

    def by_actor(ctx, filters)
      sql = "SELECT #{COLUMNS} FROM #{TABLE} WHERE #{conditions(filters).join(' AND ')} ORDER BY id DESC LIMIT #{filters[:limit]}"
      ctx.query(sql).map { |row| Event.from_row(row) }
    end

    def print_events(events, format_name, wide: false, title: nil, out: $stdout)
      case format_name
      when "json" then events.each { |e| out.puts JSON.generate(e.to_h) }
      when "tsv"
        events.each do |e|
          out.puts [e.id, e.occurred_at, e.subject_table, e.subject_id, e.action, e.actor, JSON.generate(e.changed)].join("\t")
        end
      else
        out.puts "#{title}: #{events.size} event(s)"
        events.each do |e|
          out.puts format("  %-10s %s  %-6s %-20s %s", "##{e.id}", e.occurred_at, e.action,
                          "#{e.subject_table} #{e.subject_id}", e.actor || "(no actor)")
          changes(e.changed, wide:).each { |line| out.puts "      #{line}" }
        end
      end
      0
    end

    # One line per column of an event's `changed`, values shown as JSON, long ones cut unless wide.
    def changes(changed, wide: false)
      changed.sort.map do |column, value|
        text = value.is_a?(String) ? value : JSON.generate(value)
        text = "#{text[0, 57]}..." if !wide && text.length > 60
        "#{column} = #{text}"
      end
    end

    # The row as its events build it: the insert's columns, each update's columns on top; deleted if
    # the last event is a delete. Events before an insert are
    # applied the same way, so the state is "as far as the trail knows".
    def state(events)
      columns = {}
      deleted = false
      events.each do |e|
        case e.action
        when "insert"
          columns = e.changed.dup
          deleted = false
        when "update" then columns.merge!(e.changed)
        when "delete" then deleted = true
        end
      end
      [columns, deleted]
    end

    def print_state(table, id, events, out: $stdout)
      columns, deleted = state(events)
      starts = events.first&.action || "nothing"
      out.puts "audit: #{table} #{id} as its #{events.size} event(s) build it (first event: #{starts})"
      out.puts "  deleted at #{events.last.occurred_at} by #{events.last.actor || '(no actor)'}" if deleted
      columns.sort.each { |column, value| out.puts format("  %-24s %s", column, value.is_a?(String) ? value : JSON.generate(value)) }
      0
    end
  end
end
