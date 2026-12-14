module PartnerEvents
  # Which events the feed sends next. Events of one endpoint go strictly in order, so only each active
  # endpoint's oldest pending event is a candidate, and only once it is due and not claimed by another
  # feed process. A claim is one UPDATE (no transaction is held while the event is sent) and lapses after
  # CLAIM_FOR, so an event claimed by a feed that died is sent again by another.
  module Claims
    CLAIM_FOR = 120 # seconds

    module_function

    def claim(runner:, limit: 20)
      conn = OrderEvent.connection
      ids = conn.select_values(<<~SQL)
        UPDATE order_events
           SET claimed_by = #{conn.quote(runner)}, claimed_until = clock_timestamp() + interval '#{CLAIM_FOR} seconds'
         WHERE id IN (
                 SELECT head.id
                   FROM (SELECT DISTINCT ON (e.partner_endpoint_id) e.id, e.next_attempt_at, e.claimed_until
                           FROM order_events e
                           JOIN partner_endpoints p ON p.id = e.partner_endpoint_id AND p.active
                          WHERE e.state = 'pending'
                          ORDER BY e.partner_endpoint_id, e.id) head
                  WHERE head.next_attempt_at <= clock_timestamp()
                    AND (head.claimed_until IS NULL OR head.claimed_until < clock_timestamp())
                  ORDER BY head.next_attempt_at
                  LIMIT #{Integer(limit)})
           AND state = 'pending'
           AND (claimed_until IS NULL OR claimed_until < clock_timestamp())
        RETURNING id
      SQL
      OrderEvent.includes(:partner_endpoint).where(id: ids).order(:id).to_a
    end

    # Gives back what `runner` still holds (a feed that is stopping).
    def release(runner:)
      OrderEvent.pending.where(claimed_by: runner).update_all(claimed_by: nil, claimed_until: nil)
    end
  end
end
