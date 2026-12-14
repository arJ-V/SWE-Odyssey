require "json"

class AuditTest < Minitest::Test
  A = Shiftctl::Audit

  def row(id, action, changed, actor: "key:7", at: "2026-10-01 09:00:00", table: "widgets", subject: 12)
    [id.to_s, table, subject.to_s, action, actor.to_s, at, JSON.generate(changed)]
  end

  def events
    [row(1, "insert", { "name" => "Crate", "size" => 4 }),
     row(2, "update", { "size" => 6 }, actor: "job:RepriceWidgetJob", at: "2026-10-02 10:00:00"),
     row(3, "update", { "name" => "Crate, large", "note" => "x" * 80 }, actor: "", at: "2026-10-03 11:00:00")]
  end

  def test_one_rows_trail
    ctx = fixture_ctx(results: [events])
    out, _err, code = run_captured { A.run(ctx, %w[widgets 12]) }
    assert_equal 0, code
    sql = ctx.queries.first
    assert_match(/FROM audit.audit_events WHERE subject_table = 'widgets' AND subject_id = 12 ORDER BY id LIMIT 200/, sql)
    assert_match(/^audit: widgets 12: 3 event\(s\)$/, out)
    assert_match(/^  #2\s+2026-10-02 10:00:00  update widgets 12\s+job:RepriceWidgetJob$/, out)
    assert_match(/^      size = 6$/, out)
    assert_match(/\(no actor\)/, out)
    assert_match(/note = x{57}\.\.\.$/, out)
  end

  def test_wide_keeps_long_values
    out, = run_captured { A.run(fixture_ctx(results: [events]), %w[widgets 12 --wide]) }
    assert_match(/note = x{80}$/, out)
  end

  def test_filters_become_conditions
    ctx = fixture_ctx(results: [[]])
    run_captured { A.run(ctx, %w[widgets 12 --column name --since 2026-10-01 --until 2026-10-03T12:00:00Z --limit 5]) }
    sql = ctx.queries.first
    assert_match(/occurred_at >= '2026-10-01 00:00:00\+00'/, sql)
    assert_match(/occurred_at < '2026-10-03 12:00:00\+00'/, sql)
    assert_match(/changed \? 'name'/, sql)
    assert_match(/LIMIT 5\z/, sql)
  end

  def test_by_actor_with_a_prefix
    ctx = fixture_ctx(results: [events.reverse])
    out, _err, code = run_captured { A.run(ctx, ["--actor", "job:*", "--table", "widgets"]) }
    assert_equal 0, code
    sql = ctx.queries.first
    assert_match(/actor LIKE 'job:%'/, sql)
    assert_match(/subject_table = 'widgets'/, sql)
    assert_match(/ORDER BY id DESC/, sql)
    assert_match(/^audit: actor job:\*: 3 event\(s\)$/, out)
  end

  def test_actor_quotes_and_escapes
    ctx = fixture_ctx(results: [[]])
    run_captured { A.run(ctx, ["--actor", "key:1' OR '1'='1"]) }
    assert_match(/actor = 'key:1'' OR ''1''=''1'/, ctx.queries.first)
    ctx = fixture_ctx(results: [[]])
    run_captured { A.run(ctx, ["--actor", "shift:0101_bins*"]) }
    assert_match(/actor LIKE 'shift:0101\\_bins%'/, ctx.queries.first)
  end

  def test_state_builds_the_row
    out, _err, code = run_captured { A.run(fixture_ctx(results: [events]), %w[widgets 12 --state]) }
    assert_equal 0, code
    assert_match(/build it \(first event: insert\)/, out)
    assert_match(/^  name\s+Crate, large$/, out)
    assert_match(/^  size\s+6$/, out)
  end

  def test_state_of_a_deleted_row
    trail = events + [row(4, "delete", { "name" => "Crate, large" }, actor: "key:9", at: "2026-10-04 08:00:00")]
    columns, deleted = A.state(trail.map { |r| A::Event.from_row(r) })
    assert deleted
    assert_equal 6, columns["size"]
    out, = run_captured { A.run(fixture_ctx(results: [trail]), %w[widgets 12 --state]) }
    assert_match(/deleted at 2026-10-04 08:00:00 by key:9/, out)
  end

  def test_tsv_and_json
    out, = run_captured { A.run(fixture_ctx(results: [events.first(1)]), %w[widgets 12 --format tsv]) }
    assert_equal "1\t2026-10-01 09:00:00\twidgets\t12\tinsert\tkey:7\t{\"name\":\"Crate\",\"size\":4}", out.chomp
    out, = run_captured { A.run(fixture_ctx(results: [events.first(1)]), %w[widgets 12 --format json]) }
    assert_equal({ "id" => 1, "subject_table" => "widgets", "subject_id" => 12, "action" => "insert", "actor" => "key:7",
                   "occurred_at" => "2026-10-01 09:00:00", "changed" => { "name" => "Crate", "size" => 4 } }, JSON.parse(out))
  end

  def test_refuses_what_is_not_a_name_or_number
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, ["widgets; drop", "1"]) }
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, %w[widgets twelve]) }
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, %w[widgets]) }
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, %w[widgets 1 --column bad-name]) }
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, %w[widgets 1 --format xml]) }
    assert_raises(Shiftctl::Error) { A.run(fixture_ctx, %w[--actor key:1 widgets 1]) }
  end

  def test_times
    now = Time.utc(2026, 10, 5, 12, 0, 0)
    assert_equal Time.utc(2026, 10, 5, 10, 30), A.parse_time("90m", now: now)
    assert_equal Time.utc(2026, 10, 4, 0, 0), A.parse_time("36h", now: now)
    assert_equal Time.utc(2026, 9, 28, 12, 0), A.parse_time("7d", now: now)
    assert_equal Time.utc(2026, 10, 1), A.parse_time("2026-10-01")
    assert_raises(Shiftctl::Error) { A.parse_time("last tuesday") }
  end

  def test_through_the_cli
    _out, err, code = cli("audit", "widgets")
    assert_equal 2, code
    assert_match(/audit TABLE ID/, err)
  end
end
