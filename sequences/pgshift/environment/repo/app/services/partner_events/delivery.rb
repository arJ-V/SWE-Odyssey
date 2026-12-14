require "net/http"
require "json"
require "socket"

module PartnerEvents
  # Delivers one claimed order event to its endpoint: a signed POST of the event's envelope, outside any
  # transaction (a partner may take seconds to answer, and nothing may wait inside a transaction while
  # it does). The attempt is logged in partner_deliveries; the event is then delivered, retried later
  # (PartnerEvents::Backoff) or given up (dead). An endpoint that answers 410 Gone is paused.
  class Delivery
    OPEN_TIMEOUT = 5
    READ_TIMEOUT = 10
    USER_AGENT = "Crateline-Partner-Feed/1".freeze

    Result = Struct.new(:event_id, :status, :outcome, :error, :duration_ms, keyword_init: true)

    def self.call(event, runner: default_runner, http: nil) = new(event, runner: runner, http: http).call

    def self.default_runner = "#{Socket.gethostname}:#{Process.pid}"

    # POSTs `body` to `url`; returns the status. Raises on a connection error or a timeout.
    def self.post(url, body, headers)
      uri = URI.parse(url)
      Net::HTTP.start(uri.host, uri.port, use_ssl: uri.scheme == "https", open_timeout: OPEN_TIMEOUT,
                                          read_timeout: READ_TIMEOUT) do |http|
        http.post(uri.request_uri, body, headers).code.to_i
      end
    end

    def initialize(event, runner:, http: nil)
      @event = event
      @endpoint = event.partner_endpoint
      @runner = runner
      @http = http || self.class.method(:post)
    end

    def call
      body = JSON.generate(@event.envelope)
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      status, error = begin
        [@http.call(@endpoint.url, body, headers(body)), nil]
      rescue StandardError => e
        [nil, "#{e.class}: #{e.message}".truncate(250)]
      end
      ms = ((Process.clock_gettime(Process::CLOCK_MONOTONIC) - started) * 1000).round
      error ||= "HTTP #{status}" unless status.to_i.between?(200, 299)
      outcome = settle(status, error, ms)
      Result.new(event_id: @event.id, status: status, outcome: outcome, error: error, duration_ms: ms)
    end

    private

    def headers(body)
      { "Content-Type" => "application/json", "User-Agent" => USER_AGENT, "X-Crateline-Event" => @event.event_type,
        "X-Crateline-Delivery" => "#{@event.public_id}-#{@event.attempts + 1}",
        Signature::HEADER => Signature.header(@endpoint.secret, body) }
    end

    # One short transaction: the attempt's log row and the event's new state.
    def settle(status, error, ms)
      attempt = @event.attempts + 1
      OrderEvent.transaction do
        PartnerDelivery.create!(order_event: @event, partner_endpoint: @endpoint, attempt: attempt, response_status: status,
                                duration_ms: ms, error: error, runner: @runner, attempted_at: Time.current)
        if error.nil?
          @event.update!(state: "delivered", attempts: attempt, delivered_at: Time.current, last_error: nil,
                         claimed_by: nil, claimed_until: nil)
          @endpoint.update!(failing_since: nil) if @endpoint.failing_since
          :delivered
        elsif status == 410
          @event.update!(state: "dead", attempts: attempt, last_error: error, claimed_by: nil, claimed_until: nil)
          @endpoint.pause!("the endpoint answered 410 Gone")
          :paused
        elsif Backoff.exhausted?(attempt)
          @event.update!(state: "dead", attempts: attempt, last_error: error, claimed_by: nil, claimed_until: nil)
          @endpoint.update!(failing_since: @endpoint.failing_since || Time.current)
          :dead
        else
          @event.update!(attempts: attempt, last_error: error, next_attempt_at: Backoff.delay(attempt).seconds.from_now,
                         claimed_by: nil, claimed_until: nil)
          @endpoint.update!(failing_since: @endpoint.failing_since || Time.current)
          :retry
        end
      end
    end
  end
end
