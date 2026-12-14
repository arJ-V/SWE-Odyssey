require "socket"

module Crateline
  # The worker (bin/worker): `threads` threads, each polling the jobs table for the oldest queued job
  # that is due, claimed with FOR UPDATE SKIP LOCKED, and running it. A failed job is retried three
  # times, a minute apart.
  class JobRunner
    MAX_ATTEMPTS = 3

    def initialize(threads:, poll: 0.5)
      @threads = threads
      @poll = poll
      @runner = "#{Socket.gethostname}:#{Process.pid}"
      @stop = false
    end

    def run
      %w[INT TERM].each { |sig| trap(sig) { @stop = true } }
      Rails.logger.info("worker #{@runner}: #{@threads} thread(s)")
      Array.new(@threads) { Thread.new { loop_jobs } }.each(&:join)
    end

    def work_one
      Rails.application.executor.wrap do
        job = claim
        return false unless job

        perform(job)
        true
      end
    end

    private

    def loop_jobs
      until @stop
        begin
          sleep(@poll) unless work_one
        rescue StandardError => e
          Rails.logger.error("worker: #{e.class}: #{e.message}")
          sleep(@poll)
        end
      end
    end

    def claim
      Job.transaction do
        job = Job.lock("FOR UPDATE SKIP LOCKED").where(status: "queued").where("run_at <= now()").order(:id).first
        job&.update_columns(status: "running", locked_by: @runner, locked_at: Time.current, attempts: job.attempts + 1)
        job
      end
    end

    def perform(job)
      job.job_class.constantize.new.run(**job.arguments.symbolize_keys)
      job.update_columns(status: "done", finished_at: Time.current, last_error: nil)
    rescue StandardError => e
      retry_job = job.attempts < MAX_ATTEMPTS
      job.update_columns(status: retry_job ? "queued" : "failed", last_error: "#{e.class}: #{e.message}".truncate(500),
                         run_at: retry_job ? 1.minute.from_now : job.run_at, finished_at: retry_job ? nil : Time.current)
    end
  end
end
