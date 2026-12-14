module Shiftctl
  module Explain
    # The locks of an `execute` step, from its SQL. The text is split into statements (quotes, dollar
    # quotes and comments respected) and each statement is matched by its leading words. Interpolated
    # parts of the SQL read as {...}. A statement shiftctl does not know gets a nil level ("unknown").
    module Sql
      IDENT = /(?:"[^"]+"|[\w.{}]+(?:\.(?:"[^"]+"|[\w{}]+))?)/
      L = Locks

      module_function

      # The statements of a SQL text, without comments, each trimmed.
      def statements(sql)
        out = []
        buf = +""
        i = 0
        while i < sql.length
          c = sql[i]
          if c == "-" && sql[i + 1] == "-"
            i = (sql.index("\n", i) || sql.length)
            next
          elsif c == "/" && sql[i + 1] == "*"
            i = (sql.index("*/", i + 2) || sql.length - 2) + 2
            next
          elsif c == "'" || c == '"'
            close = sql.index(c, i + 1) || (sql.length - 1)
            buf << sql[i..close]
            i = close + 1
            next
          elsif c == "$" && (tag = sql[i..][/\A\$[A-Za-z_]*\$/])
            close = sql.index(tag, i + tag.length) || sql.length
            buf << sql[i...(close + tag.length)]
            i = close + tag.length
            next
          elsif c == ";"
            out << buf.strip unless buf.strip.empty?
            buf = +""
          else
            buf << c
          end
          i += 1
        end
        out << buf.strip unless buf.strip.empty?
        out
      end

      def locks(sql)
        list = statements(sql)
        return [Lock.new("(empty SQL)", nil, "nothing to run", false)] if list.empty?

        list.flat_map { |s| statement(s) }
      end

      def created(sql)
        statements(sql).filter_map { |s| s[/\ACREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(#{IDENT})/i, 1] }.map { |t| bare(t) }
      end

      def bare(name) = name.delete('"').sub(/\Apublic\./, "")
      def lock(table, level, note = nil) = Lock.new(table && bare(table), level, note, false)

      def statement(sql)
        s = sql.gsub(/\s+/, " ")
        case s
        when /\ACREATE (?:UNIQUE )?INDEX CONCURRENTLY (?:IF NOT EXISTS )?(?:#{IDENT} )?ON (?:ONLY )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::SUE, "concurrently; no transaction")]
        when /\ACREATE (?:UNIQUE )?INDEX (?:IF NOT EXISTS )?(?:#{IDENT} )?ON (?:ONLY )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::S, "for the whole build")]
        when /\ADROP INDEX CONCURRENTLY (?:IF EXISTS )?(#{IDENT})/i
          [lock("index #{Regexp.last_match(1)}", L::SUE, "on the index's table; concurrently")]
        when /\ADROP INDEX (?:IF EXISTS )?(#{IDENT})/i
          [lock("index #{Regexp.last_match(1)}", L::AE, "on the index's table")]
        when /\AALTER TABLE (?:IF EXISTS )?(?:ONLY )?(#{IDENT}) (.*)\z/i
          alter_table(Regexp.last_match(1), Regexp.last_match(2))
        when /\AALTER INDEX (?:IF EXISTS )?(#{IDENT}) RENAME/i
          [lock("index #{Regexp.last_match(1)}", L::SUE, "rename")]
        when /\ACREATE (?:OR REPLACE )?(?:CONSTRAINT )?TRIGGER \S+ .*? ON (#{IDENT})/i
          [lock(Regexp.last_match(1), L::SRE, "creates a trigger")]
        when /\ADROP TRIGGER (?:IF EXISTS )?\S+ ON (#{IDENT})/i
          [lock(Regexp.last_match(1), L::AE, "drops a trigger")]
        when /\A(?:CREATE|DROP|ALTER) (?:OR REPLACE )?(?:FUNCTION|PROCEDURE|TYPE|SCHEMA|SEQUENCE|EXTENSION)\b/i
          [lock(nil, L::AS, "no table lock").tap { |l| l.table = s.split(" ")[0, 3].join(" ").downcase; l.new_table = true }]
        when /\ACOMMENT ON COLUMN (#{IDENT})\.\w+ IS/i, /\ACOMMENT ON TABLE (#{IDENT}) IS/i
          [lock(Regexp.last_match(1), L::SUE, "a comment")]
        when /\ACREATE (?:TEMP(?:ORARY)? )?TABLE (?:IF NOT EXISTS )?(#{IDENT})/i
          [Lock.new(bare(Regexp.last_match(1)), L::AE, "new table", true)]
        when /\ADROP TABLE (?:IF EXISTS )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::AE, "drops the table")]
        when /\ATRUNCATE (?:TABLE )?(?:ONLY )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::AE, "empties the table")]
        when /\A(?:CREATE (?:OR REPLACE )?|DROP )(?:MATERIALIZED )?VIEW (?:IF (?:NOT )?EXISTS )?(#{IDENT})/i
          view(s, Regexp.last_match(1))
        when /\AREFRESH MATERIALIZED VIEW (CONCURRENTLY )?(#{IDENT})/i
          concurrently = Regexp.last_match(1)
          [lock(Regexp.last_match(2), concurrently ? L::E : L::AE, concurrently ? "concurrently" : "rebuilds it")]
        when /\AUPDATE (?:ONLY )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::RE, "row locks on every row it changes")]
        when /\AINSERT INTO (#{IDENT})/i
          [lock(Regexp.last_match(1), L::RE, "inserts")]
        when /\ADELETE FROM (?:ONLY )?(#{IDENT})/i
          [lock(Regexp.last_match(1), L::RE, "row locks on every row it deletes")]
        when /\ALOCK (?:TABLE )?(?:ONLY )?(#{IDENT})(?: IN ([A-Z ]+?) MODE)?/i
          level = Regexp.last_match(2)&.upcase || L::AE
          [lock(Regexp.last_match(1), L.valid?(level) ? level : nil, "explicit LOCK")]
        when /\A(?:VACUUM|ANALYZE)\b(?: \(.*?\))?(?: (?:VERBOSE |FULL )*(#{IDENT}))?/i
          full = s.match?(/\AVACUUM\b.*\bFULL\b/i)
          [lock(Regexp.last_match(1) || "(every table)", full ? L::AE : L::SUE, full ? "rewrites the table" : nil)]
        when /\ADO\b/i
          [lock("DO block", nil, "a DO block: shiftctl does not read inside it")]
        when /\A(?:SET|RESET|GRANT|REVOKE|SELECT|NOTIFY)\b/i
          [Lock.new(s.split(" ").first.upcase, L::AS, "no table lock", true)]
        else
          [lock(s[0, 30], nil, "not known to shiftctl")]
        end
      end

      # ALTER TABLE's subcommands each take their own level; the statement takes the strongest.
      def alter_table(table, rest)
        actions = rest.split(/,(?![^(]*\))/).map(&:strip)
        levels = actions.map { |a| alter_action(a) }
        level = Locks.strongest(levels.map(&:first))
        note = levels.map(&:last).compact.uniq.join("; ")
        locks = [lock(table, level, note.empty? ? nil : note)]
        actions.each do |a|
          ref = a[/\bREFERENCES (#{IDENT})/i, 1]
          locks << lock(ref, L::SRE, "referenced") if ref
        end
        locks
      end

      def alter_action(action)
        case action
        when /\AVALIDATE CONSTRAINT/i then [L::SUE, "validates: reads every row"]
        when /\AADD (?:CONSTRAINT \S+ )?FOREIGN KEY.*NOT VALID/i then [L::SRE, "not validated"]
        when /\AADD (?:CONSTRAINT \S+ )?FOREIGN KEY/i then [L::SRE, "reads every row to validate"]
        when /\AADD (?:CONSTRAINT \S+ )?CHECK.*NOT VALID/i then [L::AE, "not validated"]
        when /\AADD (?:CONSTRAINT \S+ )?CHECK/i then [L::AE, "reads every row to validate"]
        when /\AALTER (?:COLUMN )?\S+ SET STATISTICS/i, /\ASET \(/i, /\ARESET \(/i, /\ACLUSTER ON/i,
             /\ASET WITHOUT CLUSTER/i
          [L::SUE, nil]
        when /\A(?:ENABLE|DISABLE) (?:ALWAYS |REPLICA )?TRIGGER/i, /\AADD (?:CONSTRAINT \S+ )?UNIQUE .*USING INDEX/i
          [L::SRE, nil]
        when /\AATTACH PARTITION/i then [L::SUE, "attach"]
        when /\AALTER (?:COLUMN )?\S+ (?:SET DATA )?TYPE/i then [L::AE, "may rewrite the table"]
        when /\AALTER (?:COLUMN )?\S+ SET NOT NULL/i then [L::AE, "reads every row to check it"]
        when /\AADD (?:COLUMN )?(?:IF NOT EXISTS )?\S+ .*DEFAULT .*\(/i
          [L::AE, action.match?(Rules::Migrations::VOLATILE) ? "rewrites the table (volatile default)" : "catalog only"]
        else [L::AE, nil]
        end
      end

      # A view's own lock; creating or replacing one reads the definition of what it selects from.
      def view(statement, name)
        if statement.match?(/\ADROP/i)
          [lock(name, L::AE, "drops the view")]
        else
          from = statement.scan(/\b(?:FROM|JOIN) (#{IDENT})/i).flatten.map { |t| bare(t) }.uniq
          [lock(name, L::AE, "the view")] + from.map { |t| lock(t, L::AS, "read by the view") }
        end
      end
    end
  end
end
