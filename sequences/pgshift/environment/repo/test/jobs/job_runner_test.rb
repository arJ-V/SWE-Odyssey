require "test_helper"

# The worker's loop, one job at a time (Crateline::JobRunner#work_one), and what ApplicationJob does
# around every job. The jobs here are the test's own; queued jobs that other code left are parked a
# year ahead for the test's transaction, so the runner sees only these. Postgres's now() is the start
# of the test's transaction, so a job meant to be due now is queued a minute back.
class JobRunnerTest < ActiveSupport::TestCase
  class RecordingJob < ApplicationJob
    cattr_accessor :calls, default: []

    def perform(label:, count: 1)
      calls << { label: label, count: count, actor: Crateline::Current.actor }
    end
  end

  class FailingJob < ApplicationJob
    def perform(reason:)
      raise ArgumentError, reason
    end
  end

  setup do
    RecordingJob.calls = []
    Job.where(status: "queued").update_all(run_at: 1.year.from_now)
  end

  teardown { Crateline::Current.reset }

  def runner = Crateline::JobRunner.new(threads: 1, poll: 0)

  test "enqueue stores the class, the arguments and when to run" do
    at = 5.minutes.from_now.change(usec: 0)
    job = RecordingJob.enqueue(run_at: at, label: "later", count: 3)
    assert_equal "JobRunnerTest::RecordingJob", job.job_class
    assert_equal({ "label" => "later", "count" => 3 }, job.arguments)
    assert_equal "queued", job.status
    assert_equal 0, job.attempts
    assert_equal at, job.run_at
  end

  test "the runner takes the oldest due job, runs it and marks it done" do
    first = RecordingJob.enqueue(run_at: 2.minutes.ago, label: "first")
    second = RecordingJob.enqueue(run_at: 1.minute.ago, label: "second")

    assert runner.work_one
    assert_equal ["first"], RecordingJob.calls.map { |c| c[:label] }
    first.reload
    assert_equal "done", first.status
    assert_equal 1, first.attempts
    assert first.finished_at
    assert_match(/:\d+\z/, first.locked_by)
    assert_equal "queued", second.reload.status
  end

  test "a job that is not due yet waits" do
    RecordingJob.enqueue(run_at: 10.minutes.from_now, label: "early")
    assert_not runner.work_one
    assert_empty RecordingJob.calls
  end

  test "a job runs as job:<class> for the audit trail, and the actor is cleared after" do
    RecordingJob.enqueue(run_at: 1.minute.ago, label: "tagged")
    runner.work_one
    call = RecordingJob.calls.first
    assert_equal "job:JobRunnerTest::RecordingJob", call[:actor]
    assert_nil Crateline::Current.actor
  end

  test "a failed job is retried a minute later with its error" do
    job = FailingJob.enqueue(run_at: 1.minute.ago, reason: "bank file missing")
    freeze_time do
      assert runner.work_one
      job.reload
      assert_equal "queued", job.status
      assert_equal 1, job.attempts
      assert_equal "ArgumentError: bank file missing", job.last_error
      assert_equal 1.minute.from_now, job.run_at
      assert_nil job.finished_at
    end
  end

  test "the third failure is final" do
    job = FailingJob.enqueue(run_at: 1.minute.ago, reason: "still missing")
    job.update_columns(attempts: Crateline::JobRunner::MAX_ATTEMPTS - 1)
    runner.work_one
    job.reload
    assert_equal "failed", job.status
    assert_equal Crateline::JobRunner::MAX_ATTEMPTS, job.attempts
    assert job.finished_at
    assert_not runner.work_one
  end

  test "an error clears once a retry succeeds" do
    job = RecordingJob.enqueue(run_at: 1.minute.ago, label: "retried")
    job.update_columns(last_error: "RuntimeError: earlier", attempts: 1)
    runner.work_one
    job.reload
    assert_equal "done", job.status
    assert_nil job.last_error
    assert_equal 2, job.attempts
  end

  test "running and finished jobs are not taken again" do
    RecordingJob.enqueue(run_at: 1.minute.ago, label: "busy").update_columns(status: "running")
    RecordingJob.enqueue(run_at: 1.minute.ago, label: "over").update_columns(status: "done")
    assert_not runner.work_one
  end
end
