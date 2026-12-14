module PartnerEvents
  # Staff sends events again (the console, `bin/rails partner_events:redeliver`): dead events back to
  # pending with a fresh count of attempts, or a delivered one once more (a partner restored its system
  # from a backup and asks for a day again). The feed sends them in order, as any other.
  module Redeliver
    class Refused < StandardError; end

    module_function

    def event!(event)
      raise Refused, "event #{event.public_id} is still pending" if event.state == "pending"
      raise Refused, "the endpoint of event #{event.public_id} is paused" unless event.partner_endpoint.active?

      event.update!(state: "pending", attempts: 0, next_attempt_at: Time.current, last_error: nil, claimed_by: nil,
                    claimed_until: nil)
      event
    end

    # Every event of `endpoint` created in `range`: dead ones, and delivered ones when `delivered` is true.
    def range!(endpoint, range, delivered: false)
      raise Refused, "the endpoint is paused" unless endpoint.active?

      states = delivered ? %w[dead delivered] : %w[dead]
      OrderEvent.where(partner_endpoint_id: endpoint.id, state: states, created_at: range)
                .update_all(state: "pending", attempts: 0, next_attempt_at: Time.current, last_error: nil,
                            claimed_by: nil, claimed_until: nil, updated_at: Time.current)
    end
  end
end
