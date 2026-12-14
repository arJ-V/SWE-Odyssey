class ExplainSqlTest < Minitest::Test
  Sql = Shiftctl::Explain::Sql
  L = Shiftctl::Explain::Locks

  def first(sql) = Sql.locks(sql).first

  def test_statements_respect_quotes_dollar_quotes_and_comments
    sql = <<~SQL
      -- a comment; with a semicolon
      UPDATE widgets SET note = 'a;b' WHERE id = 1;
      /* block; comment */ CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $body$ SELECT 1; $body$;
      SELECT "odd;name" FROM widgets
    SQL
    list = Sql.statements(sql)
    assert_equal 3, list.size
    assert_equal "UPDATE widgets SET note = 'a;b' WHERE id = 1", list[0]
    assert_match(/\$body\$ SELECT 1; \$body\$\z/, list[1])
    assert_equal 'SELECT "odd;name" FROM widgets', list[2]
  end

  def test_index_statements
    assert_equal ["widgets", L::S], first("CREATE INDEX idx ON widgets (name)").to_a[0, 2]
    assert_equal ["widgets", L::S], first("CREATE UNIQUE INDEX IF NOT EXISTS idx ON public.widgets USING btree (name)").to_a[0, 2]
    assert_equal ["widgets", L::SUE], first("CREATE INDEX CONCURRENTLY idx ON ONLY widgets (name)").to_a[0, 2]
    assert_equal ["index idx", L::AE], first("DROP INDEX idx").to_a[0, 2]
    assert_equal ["index idx", L::SUE], first("DROP INDEX CONCURRENTLY IF EXISTS idx").to_a[0, 2]
    assert_equal L::SUE, first("ALTER INDEX idx RENAME TO idx2").level
  end

  def test_alter_table_takes_its_strongest_subcommand
    assert_equal L::AE, first("ALTER TABLE widgets ADD COLUMN size integer").level
    assert_equal L::SUE, first("ALTER TABLE widgets VALIDATE CONSTRAINT c").level
    assert_equal L::SUE, first("ALTER TABLE widgets ALTER COLUMN name SET STATISTICS 500").level
    assert_equal L::SRE, first("ALTER TABLE widgets DISABLE TRIGGER widgets_touch").level
    assert_equal L::AE, first("ALTER TABLE widgets VALIDATE CONSTRAINT c, ADD COLUMN x int").level
    assert_match(/reads every row/, first("ALTER TABLE widgets ALTER COLUMN name SET NOT NULL").note)
    assert_match(/may rewrite/, first("ALTER TABLE widgets ALTER COLUMN size TYPE bigint").note)
    assert_match(/volatile/, first("ALTER TABLE widgets ADD COLUMN t uuid DEFAULT gen_random_uuid()").note)
  end

  def test_foreign_keys_lock_the_referenced_table
    locks = Sql.locks("ALTER TABLE bins ADD CONSTRAINT fk FOREIGN KEY (widget_id) REFERENCES widgets (id)")
    assert_equal [["bins", L::SRE], ["widgets", L::SRE]], locks.map { |l| [l.table, l.level] }
    assert_match(/reads every row to validate/, locks[0].note)
  end

  def test_triggers_comments_and_functions
    assert_equal ["widgets", L::SRE], first("CREATE TRIGGER t AFTER INSERT OR UPDATE ON widgets FOR EACH ROW EXECUTE FUNCTION f()").to_a[0, 2]
    assert_equal ["widgets", L::AE], first("DROP TRIGGER IF EXISTS t ON widgets").to_a[0, 2]
    assert_equal ["widgets", L::SUE], first("COMMENT ON COLUMN widgets.name IS 'x'").to_a[0, 2]
    assert_equal ["widgets", L::SUE], first("COMMENT ON TABLE public.widgets IS 'x'").to_a[0, 2]
    fn = first("DROP FUNCTION IF EXISTS f()")
    assert fn.new_table
    assert_equal "nobody (new)", fn.blocks_text
  end

  def test_data_statements
    assert_equal ["widgets", L::RE], first("UPDATE ONLY widgets SET a = 1").to_a[0, 2]
    assert_equal ["widgets", L::RE], first("INSERT INTO widgets (a) VALUES (1)").to_a[0, 2]
    assert_equal ["widgets", L::RE], first("DELETE FROM widgets WHERE a = 1").to_a[0, 2]
    assert_equal ["widgets", L::AE], first("TRUNCATE widgets").to_a[0, 2]
    assert_empty first("UPDATE widgets SET a = 1").blocks
  end

  def test_tables_views_and_explicit_locks
    created = first("CREATE TABLE IF NOT EXISTS widget_moves (id bigserial)")
    assert created.new_table
    assert_equal ["widget_moves"], Sql.created("CREATE TABLE widget_moves (id int); CREATE INDEX i ON widget_moves (id)")
    view = Sql.locks("CREATE OR REPLACE VIEW widget_names AS SELECT w.name FROM widgets w JOIN bins b ON b.widget_id = w.id")
    assert_equal [["widget_names", L::AE], ["widgets", L::AS], ["bins", L::AS]], view.map { |l| [l.table, l.level] }
    assert_equal L::AE, first("DROP VIEW IF EXISTS widget_names").level
    assert_equal L::E, first("REFRESH MATERIALIZED VIEW CONCURRENTLY widget_totals").level
    assert_equal L::SRE, first("LOCK TABLE widgets IN SHARE ROW EXCLUSIVE MODE").level
    assert_equal L::AE, first("LOCK widgets").level
    assert_nil first("LOCK TABLE widgets IN SIDEWAYS MODE").level
    assert_equal L::SUE, first("ANALYZE widgets").level
    assert_equal L::AE, first("VACUUM FULL widgets").level
  end

  def test_session_statements_and_unknowns
    assert first("SET LOCAL statement_timeout = '1min'").new_table
    unknown = first("CLUSTER widgets USING idx")
    assert_nil unknown.level
    assert_equal "not known to shiftctl", unknown.note
    assert_equal "(empty SQL)", Sql.locks("  -- nothing\n").first.table
    block = first("DO $$ BEGIN EXECUTE 'DROP TABLE x'; END $$")
    assert_equal ["DO block", nil], [block.table, block.level]
    assert_equal 1, Sql.locks("DO $$ BEGIN EXECUTE 'DROP TABLE x'; END $$").size
  end

  def test_interpolated_names_read_as_placeholders
    assert_equal "{...}", first("CREATE INDEX idx ON {...} (name)").table
  end
end
