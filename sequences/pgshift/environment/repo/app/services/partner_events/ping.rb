require "securerandom"

module PartnerEvents
  # A test delivery from the staff console, while a partner sets its endpoint up: one signed `ping`
  # event sent at once, outside the outbox (nothing is recorded or retried), and the partner's answer.
  # It uses the endpoint's current secret and URL, so it shows whether the partner verifies signatures.
  module Ping
    Result = Struct.new(:status, :duration_ms, :error, keyword_init: true) do
      def ok? = error.nil?
      def as_json(*) = to_h.merge(ok: ok?)
    end

    module_function

    def call(endpoint, http: nil)
      envelope = { id: "ping_#{SecureRandom.hex(8)}", type: "ping", created_at: Time.current.utc.iso8601(3),
                   data: { partner_endpoint_id: endpoint.id, account_code: endpoint.customer.account_code } }
      body = JSON.generate(envelope)
      headers = { "Content-Type" => "application/json", "User-Agent" => Delivery::USER_AGENT, "X-Crateline-Event" => "ping",
                  "X-Crateline-Delivery" => "#{envelope[:id]}-1", Signature::HEADER => Signature.header(endpoint.secret, body) }
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      status, error = begin
        [(http || Delivery.method(:post)).call(endpoint.url, body, headers), nil]
      rescue StandardError => e
        [nil, "#{e.class}: #{e.message}".truncate(250)]
      end
      error ||= "HTTP #{status}" unless status.to_i.between?(200, 299)
      Result.new(status: status, duration_ms: ((Process.clock_gettime(Process::CLOCK_MONOTONIC) - started) * 1000).round, error: error)
    end
  end
end
