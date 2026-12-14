module Crateline
  # Who made a change, for the audit trail (ADR 0005). The legacy audit triggers read it from a
  # session setting of the connection the change was made on:
  #
  #   key:<api key id>    a request (ApplicationController tags it before the action)
  #   job:<job class>     a job (ApplicationJob)
  #   shift:<shift id>    a backfill (Shift::Helpers#backfill_in_batches)
  #
  # Products, audited by the app, take the same value from Crateline::Current.actor.
  module Actor
    mattr_accessor :setting, default: "crateline.actor"

    module_function

    def for_key(key) = "key:#{key.id}"
    def for_job(job_class) = "job:#{job_class}"
    def for_shift(shift_id) = "shift:#{shift_id}"

    # Tags the writing connection this thread holds for the rest of the request or job.
    def tag!(actor)
      Current.actor = actor
      ActiveRecord::Base.connected_to(role: :writing) do
        conn = ApplicationRecord.lease_connection
        conn.execute("SET #{setting} = #{conn.quote(actor)}")
      end
    end

    def reset!
      Current.actor = nil
      ActiveRecord::Base.connected_to(role: :writing) do
        ApplicationRecord.lease_connection.execute("RESET #{setting}")
      end
    end
  end
end
