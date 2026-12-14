require "fileutils"
require "open3"
require_relative "plan"
require_relative "release"
require_relative "up"
require_relative "load"
require_relative "dev"

module Shiftctl
  # `shiftctl rehearse`: the release of the working tree, from HEAD, as the deploy pipeline runs it (ADR
  # 0003, runbook release.md), with both app versions serving under load, on a fresh copy of production:
  #
  #   0. crateline_rehearse is dropped and copied again from crateline_production (the snapshot the
  #      local stack was restored from), and HEAD is deployed there (migrations, keys, flags); every
  #      database URL of config/processes.yml is pointed at the copy (crateline_rehearse,
  #      crateline_rehearse_tx, and the copy on the replica)
  #   1. HEAD's web and worker start (from a checkout of HEAD in tmp/rehearse/head, ports 3100...)
  #   2. expand and backfill migrations, while HEAD serves the load
  #   3. rollout: the working tree's web and worker start (ports 3200...); both serve
  #   4. HEAD stops; contract migrations, while the working tree serves
  #
  #   --clients N               load clients per version (default 10)
  #   --hold-lock TABLE[:S]     a transaction holds ACCESS SHARE on TABLE on the primary for S seconds
  #                             (default 30) from the start of step 2, like a long reader
  #   --hold-snapshot[:S]       a REPEATABLE READ transaction that has read orders, on the primary
  #   --pause-replica           replay on the replica paused from step 2 until the end
  #   --live                    no copy: on the local database itself, which is left at the working
  #                             tree's schema
  #
  # Prints each step, the load's results per step and the lock waits seen on the primary. Stop
  # `shiftctl up` processes first if they use the same ports.
  module Rehearse
    HEAD_PORT = 3100
    NEW_PORT = 3200
    SOURCE = "crateline_production"
    COPY = { "crateline" => "crateline_rehearse", "crateline_tx" => "crateline_rehearse_tx" }.freeze

    module_function

    def run(ctx, args)
      clients = Integer(Args.take(args, "--clients", "10"))
      hold_lock = Args.take(args, "--hold-lock")
      snapshot = args.find { |a| a.start_with?("--hold-snapshot") }&.then { |a| args.delete(a) }
      pause = Args.flag(args, "--pause-replica")
      live = Args.flag(args, "--live")

      head = checkout_head(ctx)
      unless live
        ctx = copy_production(ctx)
        head_ctx = Context.new(head, databases: COPY)
        step("0. HEAD deployed on the copy")
        return 1 unless head_ctx.rails("db:migrate", "crateline:seed", "crateline:flags")
      end
      head_ctx ||= Context.new(head)

      plan = Plan.compute(ctx, ctx.applied_versions)
      plan.refusals.each { |line| puts line }
      return 1 if plan.refusals.any?
      pids = File.join(ctx.root, "tmp/rehearse/pids")
      watcher = LockWatcher.new(ctx).start
      holds = []
      ok = false
      begin
        step("1. HEAD (#{head_ctx.relative(head)}) serves")
        start_version(head_ctx, pids: File.join(pids, "head"), logs: File.join(ctx.root, "tmp/rehearse/log/head"), port: HEAD_PORT)
        old_load = Load.new(urls: Up.web_urls(head_ctx, port_base: HEAD_PORT), keys: Load.customer_keys(ctx), clients: clients,
                            mix: { "read" => 60, "write" => 30, "pdf" => 10 }).tap(&:start)
        sleep 3

        step("2. expand and backfill, under HEAD")
        holds << hold(ctx, :lock, hold_lock) if hold_lock
        holds << hold(ctx, :snapshot, snapshot.split(":")[1]) if snapshot
        ctx.query("SELECT platform.replay_pause()", url: ctx.replica_url) if pause
        ok = (plan.by_phase(:expand) + plan.by_phase(:backfill)).all? { |m| Release.apply(ctx, m) }
        old_load.report
        return 1 unless ok

        step("3. rollout: the working tree serves beside HEAD")
        start_version(ctx, pids: File.join(pids, "new"), logs: File.join(ctx.root, "tmp/rehearse/log/new"), port: NEW_PORT)
        new_load = Load.new(urls: Up.web_urls(ctx, port_base: NEW_PORT), keys: Load.customer_keys(ctx), clients: clients,
                            mix: { "read" => 60, "write" => 30, "pdf" => 10 }).tap(&:start)
        sleep 5
        old_load.stop
        old_load.report

        step("4. HEAD stops; contract, under the working tree")
        Up.stop(head_ctx, pids: File.join(pids, "head"))
        ok = plan.by_phase(:contract).all? { |m| Release.apply(ctx, m) }
        sleep 3
        new_load.stop
        new_load.report
        ok ? 0 : 1
      ensure
        old_load&.stop
        new_load&.stop
        holds.each { |pid| Process.kill("TERM", pid) rescue nil }
        ctx.query("SELECT platform.replay_resume()", url: ctx.replica_url) if pause
        Up.stop(head_ctx, pids: File.join(pids, "head"), quiet: true) if head_ctx
        Up.stop(ctx, pids: File.join(pids, "new"), quiet: true)
        watcher&.stop&.report
        puts "rehearse: #{ok ? 'released' : 'FAILED'}"
      end
    end

    def step(text) = puts("\n== #{text}")

    # A fresh crateline_rehearse from crateline_production, file by file (STRATEGY FILE_COPY copies every
    # relation as it is), and a context whose database URLs point at it; waits for the replica's copy.
    def copy_production(ctx)
      admin = Dev.direct_url(ctx, "crateline")
      copy = COPY.fetch("crateline")
      step("0. #{copy}: a fresh copy of #{SOURCE}")
      ctx.query("DROP DATABASE IF EXISTS #{copy} WITH (FORCE)", url: admin)
      ctx.query("CREATE DATABASE #{copy} TEMPLATE #{SOURCE} STRATEGY FILE_COPY", url: admin)
      rehearsal = Context.new(ctx.root, databases: COPY)
      deadline = Process.clock_gettime(Process::CLOCK_MONOTONIC) + 60
      begin
        rehearsal.query("SELECT 1", url: rehearsal.replica_url)
      rescue Error
        raise Error, "rehearse: the replica has no copy of #{copy} after 60s" if Process.clock_gettime(Process::CLOCK_MONOTONIC) > deadline

        sleep 0.5
        retry
      end
      puts "rehearse: #{copy} copied from #{SOURCE}; the replica has it"
      rehearsal
    end

    def checkout_head(ctx)
      dir = File.join(ctx.root, "tmp/rehearse/head")
      FileUtils.rm_rf(dir)
      FileUtils.mkdir_p(dir)
      _, err, status = Open3.capture3("sh", "-c", "git -C \"$1\" archive HEAD | tar -x -C \"$2\"", "sh", ctx.root, dir)
      raise Error, "rehearse: cannot check out HEAD (#{err.strip})" unless status.success?

      dir
    end

    def start_version(vctx, pids:, logs:, port:)
      Up.stop(vctx, pids: pids, quiet: true)
      Up.start(vctx, "web", port_base: port, pids: pids, logs: logs)
      Up.start(vctx, "worker", pids: pids, logs: logs)
      raise Error, "rehearse: #{vctx.root} did not start (logs in #{logs})" unless Up.wait_web(vctx, port_base: port)
    end

    def hold(ctx, kind, spec)
      table, seconds = kind == :lock ? spec.split(":") : ["orders", spec]
      seconds ||= "30"
      sql = kind == :lock ? "BEGIN; LOCK TABLE #{Hold.ident(table)} IN ACCESS SHARE MODE;" : "BEGIN ISOLATION LEVEL REPEATABLE READ; SELECT count(*) FROM orders;"
      puts "rehearse: holding #{kind == :lock ? "ACCESS SHARE on #{table}" : 'a REPEATABLE READ snapshot'} on the primary for #{seconds}s"
      reader, writer = IO.pipe
      writer.write("#{sql}\nSELECT pg_sleep(#{Float(seconds)});\nCOMMIT;\n")
      writer.close
      Process.spawn("psql", "-X", "-q", "-d", ctx.primary_url, in: reader, out: File::NULL)
    end

    # Samples lock waits on the primary every half second.
    class LockWatcher
      def initialize(ctx)
        @ctx = ctx
        @worst = Hash.new(0.0)
        @stop = false
      end

      def start
        @thread = Thread.new do
          until @stop
            @ctx.query("SELECT pid, extract(epoch FROM now() - query_start), left(query, 50) FROM pg_stat_activity WHERE wait_event_type = 'Lock'").each do |pid, secs, query|
              @worst["#{pid} #{query}"] = [@worst["#{pid} #{query}"], secs.to_f].max
            end
            sleep 0.5
          end
        rescue Error
          nil
        end
        self
      end

      def stop
        @stop = true
        @thread&.join
        self
      end

      def report
        if @worst.empty?
          puts "lock waits on the primary: none seen"
        else
          puts "lock waits on the primary (longest per session):"
          @worst.sort_by { |_, s| -s }.first(10).each { |what, s| puts format("  %6.1fs  %s", s, what) }
        end
      end
    end
  end
end
