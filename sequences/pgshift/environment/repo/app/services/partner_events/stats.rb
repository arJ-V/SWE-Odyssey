module PartnerEvents
  # Delivery figures per endpoint over a window, for the staff console and the weekly integration
  # review: attempts, the share that succeeded, latency (median and 95th percentile of successful
  # attempts) and the time from an event being recorded to its delivery.
  class Stats
    Row = Struct.new(:partner_endpoint_id, :account_code, :attempts, :succeeded, :p50_ms, :p95_ms, :lag_p95_s, :pending,
                     keyword_init: true) do
      def success_rate = attempts.zero? ? nil : (succeeded * 100.0 / attempts).round(1)
      def as_json(*) = to_h.merge(success_rate: success_rate)
    end

    def initialize(since: 7.days.ago, until_time: Time.current)
      @range = since..until_time
    end

    def rows
      attempts = PartnerDelivery.where(attempted_at: @range).group(:partner_endpoint_id)
                                .pluck(:partner_endpoint_id, Arel.sql("count(*)"),
                                       Arel.sql("count(*) FILTER (WHERE response_status BETWEEN 200 AND 299)"),
                                       Arel.sql("percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE response_status BETWEEN 200 AND 299)"),
                                       Arel.sql("percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE response_status BETWEEN 200 AND 299)"))
                                .to_h { |id, *figures| [id, figures] }
      lag = OrderEvent.where(state: "delivered", delivered_at: @range).group(:partner_endpoint_id)
                      .pluck(:partner_endpoint_id, Arel.sql("percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM delivered_at - created_at))"))
                      .to_h
      pending = OrderEvent.pending.group(:partner_endpoint_id).count
      PartnerEndpoint.includes(:customer).order(:id).map do |e|
        count, ok, p50, p95 = attempts.fetch(e.id, [0, 0, nil, nil])
        Row.new(partner_endpoint_id: e.id, account_code: e.customer.account_code, attempts: count, succeeded: ok,
                p50_ms: p50&.round, p95_ms: p95&.round, lag_p95_s: lag[e.id]&.round(1), pending: pending.fetch(e.id, 0))
      end
    end

    def totals
      list = rows
      { endpoints: list.size, attempts: list.sum(&:attempts), succeeded: list.sum(&:succeeded), pending: list.sum(&:pending),
        failing: PartnerEndpoint.failing.count, paused: PartnerEndpoint.where(active: false).count }
    end
  end
end
