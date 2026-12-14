class ExplainTest < Minitest::Test
  E = Shiftctl::Explain
  L = Shiftctl::Explain::Locks

  def explain(version, root: ShiftctlTest::FIXTURE)
    ctx = Shiftctl::Context.new(root)
    E.explain(ctx, migration(ctx, version), E::Catalog.for(ctx))
  end

  def rows(e) = e.steps.flat_map { |s| s.locks.map { |l| [s.number, s.label, l.table, l.level] } }

  def test_catalog_reads_the_trees_framework
    catalog = E::Catalog.for(Shiftctl::Context.new(ShiftctlTest::FIXTURE))
    assert_includes catalog.steps, :rename_index
    refute_includes catalog.steps, :rename_table, "the fixture's STEP_METHODS has no rename_table"
    assert_equal %i[add_index_concurrently sync_columns drop_sync backfill_in_batches], catalog.helpers
    assert_equal 2, catalog.sources.size
  end

  def test_catalog_falls_back_without_the_framework
    catalog = E::Catalog.new(steps_path: "/nonexistent.rb", helpers_path: nil)
    assert_equal E::Catalog::DEFAULT_STEPS, catalog.steps
    assert_equal E::Catalog::DEFAULT_HELPERS, catalog.helpers
    assert_empty catalog.sources
  end

  def test_catalog_on_the_real_tree_matches_safe_migration
    catalog = E::Catalog.for(Shiftctl::Context.new(ShiftctlTest::TREE))
    assert_includes catalog.steps, :execute
    assert_includes catalog.helpers, :backfill_in_batches
    refute_includes catalog.helpers, :sync_function, "a private helper is not a step"
  end

  def test_create_table_with_a_foreign_key
    e = explain("20250101090000")
    assert e.transactional
    assert_equal [1, "create_table bins", "bins", L::AE], rows(e)[0]
    assert_equal [1, "create_table bins", "widgets", L::SRE], rows(e)[1]
    assert e.steps[0].locks[0].new_table
    refute e.steps[0].locks[1].new_table
  end

  def test_a_step_on_a_table_made_earlier_blocks_nobody
    e = explain("20250101090000")
    index = e.steps[1]
    assert_equal "add_index bins", index.label
    assert_equal L::S, index.locks[0].level
    assert index.locks[0].new_table
    assert_equal "nobody (new)", index.locks[0].blocks_text
    assert_nil index.strongest
  end

  def test_add_column_on_a_table_in_use
    e = explain("20250101090000")
    column = e.steps[2]
    assert_equal "add_column widgets.bin_count", column.label
    assert_equal L::AE, column.strongest
    assert_equal %w[reads writes], column.locks[0].blocks
    assert_equal "catalog only", column.locks[0].note
  end

  def test_concurrent_index_and_down_skipped
    e = explain("20250102090000")
    refute e.transactional
    assert_equal :up, e.entry
    assert_equal 1, e.steps.size, "the down's remove_index is not a release step"
    step = e.steps.first
    assert_equal "add_index_concurrently widgets.index_widgets_on_name", step.label
    assert_equal L::SUE, step.strongest
    assert_equal "schema changes", step.locks[0].blocks_text
  end

  def test_helpers_and_volatile_default
    e = explain("20250103090000")
    assert_equal ["add_column widgets.label", "sync_columns widgets.name->label", "add_column widgets.token"], e.steps.map(&:label)
    assert_equal L::SRE, e.steps[1].strongest
    assert_equal ["writes"], e.steps[1].locks[0].blocks
    assert_match(/rewrites the table/, e.steps[2].locks[0].note)
  end

  def test_backfill_in_batches
    e = explain("20250103090100")
    step = e.steps.first
    assert_equal L::RE, step.strongest
    assert_equal "row locks, 500 rows per transaction", step.locks[0].note
    assert_empty step.locks[0].blocks
  end

  def test_execute_splits_statements_and_reads_each
    e = explain("20250104090000")
    assert_equal 2, e.steps.size
    first = e.steps.first.locks
    assert_equal ["create or replace", "widgets", "bins", "widgets", "widgets"], first.map(&:table)
    assert_equal [L::AS, L::SRE, L::SRE, L::SRE, L::SUE], first.map(&:level)
    assert first[0].new_table, "a function takes no table lock"
    assert_match(/not validated/, first[2].note)
    second = e.steps.last.locks
    assert_equal [["bins", L::SUE]], second.map { |l| [l.table, l.level] }
  end

  def test_contract_steps
    e = explain("20250105090000")
    assert_equal [L::AE, L::AE, L::AE], e.steps.map(&:strongest)
    assert_equal "reads every row to check it", e.steps[2].locks[0].note
  end

  def test_loops_conditions_methods_and_writes_outside_steps
    e = explain("20250106090000")
    labels = e.steps.map(&:label)
    assert_equal ["add_column bins.column", "add_column bins.capacity", "add_check_constraint bins"], labels
    assert_equal [:repeated], e.steps[0].flags
    assert_equal [:conditional], e.steps[1].flags
    assert_equal "not validated (validate: false)", e.steps[2].locks[0].note
    assert_equal 1, e.outside.size
    assert_match(/Bin.where\(aisle: nil\).update_all/, e.outside.first.code)
  end

  def test_unknown_sql_and_explicit_lock
    e = explain("20250107090000")
    assert_equal [L::SRE, nil, L::SUE], e.steps.map { |s| s.locks.first.level }
    assert_equal "?", e.steps[1].locks.first.blocks_text
  end

  def test_legacy_migration_is_marked
    e = explain("20240101090000")
    assert e.legacy
    assert_equal ["create_table widgets"], e.steps.map(&:label)
  end

  def test_text_report
    out, err, code = cli("plan", "--explain", "20250101090000", "20250102")
    assert_equal 0, code
    assert_match(/^expand  20250101090000  0101-bins  db\/migrate\/20250101090000_create_bins.rb$/, out)
    assert_match(/one transaction: each lock below is held until the migration commits/, out)
    assert_match(/disable_ddl_transaction!: each step commits on its own/, out)
    assert_match(/^\s+3  add_column widgets.bin_count\s+ACCESS EXCLUSIVE\s+widgets\s+reads, writes\s+catalog only$/, out)
    assert_match(/1 take ACCESS EXCLUSIVE on a table already in use/, out)
    assert_match(/plan --explain: 2 migration\(s\), 4 step\(s\), 0 refusal\(s\)/, err)
  end

  def test_tsv_report
    out, _err, code = cli("plan", "--explain", "--format", "tsv", "20250103090100")
    assert_equal 0, code
    assert_equal "20250103090100\tbackfill\t0103-widget-label\t1\tbackfill_in_batches\twidgets\twidgets\tROW EXCLUSIVE\t\tthe step ends\t7\t", out.chomp
  end

  def test_pending_migrations_without_a_database
    out, err, code = cli("plan", "--explain", "--applied", "20240101090000,20250101090000,20250102090000,20250103090000,20250103090100,20250104090000,20250105090000")
    assert_equal 0, code
    assert_match(/0105-bin-tidy/, out)
    refute_match(/0101-bins/, out)
    assert_match(/2 migration\(s\)/, err)
  end

  def test_refusals_are_reported
    out, _err, code = cli("plan", "--explain", "--applied", "20240101090000")
    assert_equal 0, code, out
    _out, _err, code = cli("plan", "--explain", "--applied", "20240101090000", "--explain-nothing")
    assert_equal 2, code
  end

  def test_unknown_version
    _out, err, code = cli("plan", "--explain", "1999")
    assert_equal 2, code
    assert_match(/no migration 1999/, err)
    _out, err, = cli("plan", "--explain", "2025010")
    assert_match(/matches \d+ migrations/, err)
  end

  def test_by_path
    out, _err, code = cli("plan", "--explain", "db/migrate/20250105090000_contract_widget_name.rb")
    assert_equal 0, code
    assert_match(/drop_sync widgets.name->label/, out)
  end

  def test_every_real_migration_explains
    ctx = Shiftctl::Context.new(ShiftctlTest::TREE)
    catalog = E::Catalog.for(ctx)
    ctx.migrations.each do |m|
      e = E.explain(ctx, m, catalog)
      assert_nil m.parse_error, m.rel
      assert e.entry, "#{m.rel}: no up or change"
      refute_empty e.steps, "#{m.rel}: no steps"
      e.steps.each { |s| refute_empty s.locks, "#{m.rel} step #{s.number}: no lock" }
    end
  end
end
