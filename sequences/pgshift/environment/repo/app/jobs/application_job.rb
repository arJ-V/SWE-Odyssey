# A job for the worker (bin/worker): `SomeJob.enqueue(**args)` queues it in the jobs table; the worker
# calls `run(**args)`, which tags the job's changes for the audit trail (job:<class>) around `perform`.
class ApplicationJob
  def self.enqueue(run_at: Time.current, **args)
    Job.create!(job_class: name, arguments: args, status: "queued", run_at: run_at, attempts: 0)
  end

  def run(**args)
    around_perform { perform(**args) }
  end

  private

  def around_perform
    Crateline::Actor.tag!(Crateline::Actor.for_job(self.class.name))
    yield
  ensure
    Crateline::Actor.reset!
  end
end
