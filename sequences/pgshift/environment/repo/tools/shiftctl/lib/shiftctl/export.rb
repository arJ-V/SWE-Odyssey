require "json"
require "socket"
require "time"

module Shiftctl
  # The month-end statement export's runs (export_runs, Statements::Export, bin/exporter):
  #
  #   shiftctl export status [--month YYYY-MM] [--limit N]
  #       runs, newest first: month, status, statements, start, how long it took (or has taken), and
  #       the runner; a run still "running" whose runner was on this host and is gone is shown as such
  #   shiftctl export check YYYY-MM [--dir DIR]
  #       the month's latest finished run against its output directory: statements.jsonl has one line
  #       per statement the run counted, each line's account has its PDF and no PDF is left over, each
  #       statement's total is the sum of its invoices, and no invoice number is on two statements
  #
  # Status reads export_runs on the primary; check reads the files only (and the run, for its count
  # and directory, unless --dir is given).
  module Export
    MONTH = /\A\d{4}-\d{2}\z/
    Run = Struct.new(:id, :month, :status, :statements, :started_at, :finished_at, :output_dir, :runner) do
      def self.from_row(row)
        id, month, status, statements, started, finished, dir, runner = row
        new(id.to_i, month, status, statements.to_i, time(started), time(finished), dir.to_s.empty? ? nil : dir,
            runner.to_s.empty? ? nil : runner)
      end

      def self.time(text) = text.to_s.empty? ? nil : Time.parse("#{text} UTC")

      def seconds(now: Time.now.utc) = ((finished_at || now) - started_at)
      def host = runner&.split(":", 2)&.first
      def pid = runner&.split(":", 2)&.last.to_i
    end

    Finding = Struct.new(:what, :detail) do
      def to_s = "  #{what}: #{detail}"
    end

    COLUMNS = "id, month, status, statements, to_char(started_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), " \
              "coalesce(to_char(finished_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), ''), " \
              "coalesce(output_dir, ''), coalesce(runner, '')".freeze

    module_function

    def run(ctx, args)
      case (sub = args.shift)
      when "status" then status(ctx, args)
      when "check" then check(ctx, args)
      else raise Error, "export status [--month YYYY-MM] [--limit N] | export check YYYY-MM [--dir DIR] (not #{sub.inspect})"
      end
    end

    def month!(month)
      raise Error, "export: #{month.inspect} is not a month (YYYY-MM)" unless month.to_s.match?(MONTH)

      month
    end

    def runs(ctx, month: nil, limit: 20, finished_only: false)
      where = []
      where << "month = '#{month!(month)}'" if month
      where << "status = 'done'" if finished_only
      sql = "SELECT #{COLUMNS} FROM export_runs#{" WHERE #{where.join(' AND ')}" if where.any?} ORDER BY started_at DESC, id DESC LIMIT #{Integer(limit)}"
      ctx.query(sql).map { |row| Run.from_row(row) }
    end

    def status(ctx, args, now: Time.now.utc, out: $stdout)
      month = Args.take(args, "--month")
      limit = Args.take(args, "--limit", "20")
      list = runs(ctx, month: month, limit: limit)
      out.puts "export: #{list.size} run(s)#{" of #{month}" if month}, newest first"
      return 0 if list.empty?

      out.puts format("  %-6s %-8s %-8s %10s  %-19s %9s  %s", "id", "month", "status", "statements", "started (UTC)", "took", "runner")
      list.each do |r|
        out.puts format("  %-6d %-8s %-8s %10d  %-19s %9s  %s%s", r.id, r.month, r.status, r.statements,
                        r.started_at&.strftime("%Y-%m-%d %H:%M:%S"), duration(r.seconds(now: now)), r.runner || "-", note(r))
      end
      0
    end

    # "(still running)", or "(runner gone)" when the runner was this host and its process is not alive.
    def note(run, hostname: Socket.gethostname)
      return "" unless run.status == "running"
      return "  (still running)" unless run.host == hostname && run.pid.positive?

      alive?(run.pid) ? "  (still running)" : "  (runner gone: the run did not finish)"
    end

    def alive?(pid)
      Process.kill(0, pid)
      true
    rescue Errno::ESRCH
      false
    rescue Errno::EPERM
      true
    end

    def duration(seconds)
      seconds = seconds.round
      return "#{seconds}s" if seconds < 120
      return format("%dm%02ds", seconds / 60, seconds % 60) if seconds < 3600

      format("%dh%02dm", seconds / 3600, (seconds % 3600) / 60)
    end

    def check(ctx, args, out: $stdout)
      month = month!(args.shift)
      dir = Args.take(args, "--dir")
      expected = nil
      unless dir
        run = runs(ctx, month: month, limit: 1, finished_only: true).first
        raise Error, "export check: no finished run of #{month} in export_runs" unless run
        raise Error, "export check: run #{run.id} recorded no output directory" unless run.output_dir

        dir = run.output_dir
        expected = run.statements
        out.puts "export check: run #{run.id} of #{month}, #{run.statements} statement(s), #{dir}"
      end
      dir = File.expand_path(dir, ctx.root)
      findings = check_dir(dir, expected: expected)
      findings.each { |f| out.puts f }
      warn "export check: #{findings.size} finding(s)"
      findings.empty? ? 0 : 1
    end

    # What is wrong with an export directory; empty when it is whole.
    def check_dir(dir, expected: nil)
      jsonl = File.join(dir, "statements.jsonl")
      return [Finding.new("missing", jsonl)] unless File.file?(jsonl)

      findings = []
      accounts = []
      numbers = Hash.new { |h, k| h[k] = [] }
      File.foreach(jsonl).with_index(1) do |line, n|
        statement = begin
          JSON.parse(line)
        rescue JSON::ParserError
          findings << Finding.new("statements.jsonl:#{n}", "not JSON")
          next
        end
        account = statement["account_code"].to_s
        accounts << account
        invoices = Array(statement["invoices"])
        sum = invoices.sum { |i| i["total_cents"].to_i }
        if sum != statement["total_cents"].to_i
          findings << Finding.new("statements.jsonl:#{n}", "#{account}: total #{statement['total_cents']} is not the sum of its invoices (#{sum})")
        end
        invoices.each { |i| numbers[i["number"]] << account }
      end
      if expected && accounts.size != expected
        findings << Finding.new("statements.jsonl", "#{accounts.size} line(s), the run counted #{expected}")
      end
      accounts.tally.each { |a, c| findings << Finding.new("statements.jsonl", "#{a} has #{c} statements") if c > 1 }
      numbers.each { |number, on| findings << Finding.new("invoice #{number}", "on #{on.uniq.join(', ')}") if on.size > 1 }
      pdfs = Dir[File.join(dir, "*.pdf")].map { |p| File.basename(p, ".pdf") }
      (accounts - pdfs).uniq.each { |a| findings << Finding.new("#{a}.pdf", "missing") }
      (pdfs - accounts).each { |a| findings << Finding.new("#{a}.pdf", "no statement in statements.jsonl") }
      Dir[File.join(dir, "*.pdf")].each { |p| findings << Finding.new(File.basename(p), "empty") if File.size(p).zero? }
      findings
    end
  end
end
