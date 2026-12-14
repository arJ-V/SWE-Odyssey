module Crateline
  # Per-request (and per-job) state: the API key that authenticated and the audit actor.
  class Current < ActiveSupport::CurrentAttributes
    attribute :api_key, :actor
  end
end
