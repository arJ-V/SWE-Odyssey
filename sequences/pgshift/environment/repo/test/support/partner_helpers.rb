# Helpers for the partner events and staff console tests: endpoints, a stubbed partner, and requests
# with a key.
module PartnerHelpers
  def endpoint!(account_code = "ALD-0001", url: "https://pos.example/hooks", event_types: [], active: true)
    customer = Customer.find_by!(account_code: account_code)
    PartnerEndpoint.create!(customer: customer, url: url, event_types: event_types, active: active,
                            secret: PartnerEndpoint.new_secret, created_by: "key:1")
  end

  # A partner that answers `statuses` in turn (the last one from then on) and keeps what it was sent.
  class StubPartner
    attr_reader :calls

    def initialize(*statuses)
      @statuses = statuses
      @calls = []
    end

    def call(url, body, headers)
      @calls << { url: url, body: body, headers: headers }
      status = @statuses.size > 1 ? @statuses.shift : @statuses.first
      raise status if status.is_a?(Exception)

      status
    end
  end

  def submit!(order)
    order.update!(status: "submitted", submitted_at: Time.current)
    order
  end

  def auth(token = staff_token) = { "Authorization" => "Bearer #{token}" }
end
