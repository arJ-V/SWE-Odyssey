module PartnerEvents
  # When the feed tries a failed delivery again: after 30 s, 1, 5, 15 and 30 minutes, then hourly, up to
  # OrderEvent::MAX_ATTEMPTS attempts (about seven hours in all), with up to 10% jitter so a partner
  # that comes back is not hit by every waiting event at once.
  module Backoff
    SCHEDULE = [30, 60, 300, 900, 1800].freeze
    HOURLY = 3600

    module_function

    def delay(attempts, rnd: Random)
      base = SCHEDULE.fetch(attempts - 1, HOURLY)
      base + (base * 0.1 * rnd.rand).round
    end

    def exhausted?(attempts) = attempts >= OrderEvent::MAX_ATTEMPTS
  end
end
