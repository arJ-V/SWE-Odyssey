require "json"

class ExportTest < Minitest::Test
  X = Shiftctl::Export

  def run_row(id, month, status, statements, started, finished, dir: "tmp/exports/#{month}", runner: "web-1:4242")
    [id.to_s, month, status, statements.to_s, started, finished.to_s, dir.to_s, runner.to_s]
  end

  def statement(account, totals, number_base: 100)
    invoices = totals.each_with_index.map { |t, i| { "number" => "INV-2026-#{format('%06d', number_base + i)}", "total_cents" => t } }
    { "month" => "2026-10", "account_code" => account, "invoices" => invoices, "total_cents" => totals.sum, "balance_cents" => 0 }
  end

  def export_dir(statements, pdfs: nil)
    dir = Dir.mktmpdir("export-check")
    (@scratch ||= []) << dir
    File.write(File.join(dir, "statements.jsonl"), statements.map { |s| JSON.generate(s) }.join("\n") + "\n")
    (pdfs || statements.map { |s| s["account_code"] }).each { |a| File.write(File.join(dir, "#{a}.pdf"), "%PDF-1.4\n") }
    dir
  end

  def test_status_lists_runs
    rows = [run_row(9, "2026-10", "done", 412, "2026-11-01 02:00:00", "2026-11-01 02:41:07"),
            run_row(8, "2026-09", "failed", 37, "2026-10-01 02:00:00", "2026-10-01 02:03:10"),
            run_row(7, "2026-08", "done", 405, "2026-09-01 02:00:00", "2026-09-01 04:05:00", runner: "")]
    ctx = fixture_ctx(results: [rows])
    out, _err, code = run_captured { X.status(ctx, [], now: Time.utc(2026, 11, 2)) }
    assert_equal 0, code
    assert_match(/ORDER BY started_at DESC, id DESC LIMIT 20\z/, ctx.queries.first)
    assert_match(/^export: 3 run\(s\), newest first$/, out)
    assert_match(/^  9\s+2026-10\s+done\s+412  2026-11-01 02:00:00\s+41m07s  web-1:4242$/, out)
    assert_match(/^  8 .* failed .* 3m10s  web-1:4242$/, out)
    assert_match(/^  7 .* 2h05m  -$/, out)
  end

  def test_status_of_a_month
    ctx = fixture_ctx(results: [[]])
    out, = run_captured { X.status(ctx, ["--month", "2026-10", "--limit", "3"]) }
    assert_match(/WHERE month = '2026-10' ORDER BY/, ctx.queries.first)
    assert_match(/LIMIT 3\z/, ctx.queries.first)
    assert_match(/0 run\(s\) of 2026-10/, out)
    assert_raises(Shiftctl::Error) { X.status(fixture_ctx, ["--month", "Oct"]) }
  end

  def test_a_running_run
    here = Socket.gethostname
    running = X::Run.from_row(run_row(10, "2026-11", "running", 0, "2026-12-01 02:00:00", "", runner: "#{here}:#{Process.pid}"))
    assert_equal "  (still running)", X.note(running)
    gone = X::Run.from_row(run_row(11, "2026-11", "running", 0, "2026-12-01 02:00:00", "", runner: "#{here}:999999999"))
    assert_match(/runner gone/, X.note(gone))
    elsewhere = X::Run.from_row(run_row(12, "2026-11", "running", 0, "2026-12-01 02:00:00", "", runner: "another-host:1"))
    assert_equal "  (still running)", X.note(elsewhere)
    done = X::Run.from_row(run_row(13, "2026-11", "done", 3, "2026-12-01 02:00:00", "2026-12-01 02:00:09"))
    assert_equal "", X.note(done)
    assert_in_delta 9.0, done.seconds
  end

  def test_durations
    assert_equal "59s", X.duration(59.4)
    assert_equal "2m00s", X.duration(120)
    assert_equal "1h59m", X.duration(7199)
    assert_equal "2h00m", X.duration(7200)
  end

  def test_check_a_whole_export
    dir = export_dir([statement("ALD-0001", [1200, 800]), statement("BRA-0002", [500], number_base: 200)])
    assert_empty X.check_dir(dir, expected: 2)
  end

  def test_check_finds_what_is_wrong
    bad_total = statement("COR-0003", [100, 100]).merge("total_cents" => 250)
    twice = statement("DUN-0004", [300], number_base: 100)
    dir = export_dir([statement("ALD-0001", [1200, 800]), bad_total, twice], pdfs: %w[ALD-0001 COR-0003 ZED-0009])
    File.write(File.join(dir, "COR-0003.pdf"), "")
    found = X.check_dir(dir, expected: 4).map(&:to_s)
    assert_includes found, "  statements.jsonl:2: COR-0003: total 250 is not the sum of its invoices (200)"
    assert_includes found, "  statements.jsonl: 3 line(s), the run counted 4"
    assert(found.any? { |f| f.start_with?("  invoice INV-2026-000100: on ") })
    assert_includes found, "  DUN-0004.pdf: missing"
    assert_includes found, "  ZED-0009.pdf: no statement in statements.jsonl"
    assert_includes found, "  COR-0003.pdf: empty"
  end

  def test_check_a_directory_without_statements
    dir = Dir.mktmpdir("export-check")
    (@scratch ||= []) << dir
    assert_equal ["missing"], X.check_dir(dir).map(&:what)
  end

  def test_check_through_the_run
    dir = export_dir([statement("ALD-0001", [1200])])
    ctx = fixture_ctx(results: [[run_row(9, "2026-10", "done", 1, "2026-11-01 02:00:00", "2026-11-01 02:01:00", dir: dir)]])
    out, err, code = run_captured { X.run(ctx, %w[check 2026-10]) }
    assert_equal 0, code, out
    assert_match(/WHERE month = '2026-10' AND status = 'done'/, ctx.queries.first)
    assert_match(/run 9 of 2026-10, 1 statement/, out)
    assert_match(/0 finding/, err)
  end

  def test_check_with_a_directory_needs_no_database
    dir = export_dir([statement("ALD-0001", [1200])])
    ctx = fixture_ctx(results: [])
    _out, _err, code = run_captured { X.run(ctx, ["check", "2026-10", "--dir", dir]) }
    assert_equal 0, code
    assert_empty ctx.queries
  end

  def test_check_without_a_finished_run
    assert_raises(Shiftctl::Error) { X.run(fixture_ctx(results: [[]]), %w[check 2026-10]) }
    assert_raises(Shiftctl::Error) { X.run(fixture_ctx, %w[check October]) }
    assert_raises(Shiftctl::Error) { X.run(fixture_ctx, %w[rerun]) }
  end
end
