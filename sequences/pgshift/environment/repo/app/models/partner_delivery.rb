# One attempt to deliver an order event to a partner (PartnerEvents::Delivery): the status the partner
# answered (nil when it did not answer), how long it took, and the error.
class PartnerDelivery < ApplicationRecord
  belongs_to :order_event
  belongs_to :partner_endpoint

  scope :recent, -> { order(attempted_at: :desc, id: :desc) }

  def success? = response_status.to_i.between?(200, 299)

  def as_staff_json
    { id: id, order_event_id: order_event_id, attempt: attempt, response_status: response_status, duration_ms: duration_ms,
      error: error, runner: runner, attempted_at: attempted_at }
  end
end
