# One order event in the partner outbox: written by PartnerEvents::Recorder
# in the transaction that changed the order, then delivered by bin/partner-feed. States:
#
#   pending    waiting for its first or next attempt (next_attempt_at)
#   delivered  the partner answered 2xx
#   dead       given up after MAX_ATTEMPTS, or its endpoint was removed; staff may redeliver it
#
# A new row wakes the feed with NOTIFY order_events (sent at commit, so the feed never sees a row before
# it is visible). The feed also polls, so a missed notification only delays a delivery.
class OrderEvent < ApplicationRecord
  STATES = %w[pending delivered dead].freeze
  CHANNEL = "order_events".freeze
  MAX_ATTEMPTS = 12

  belongs_to :order
  belongs_to :customer
  belongs_to :partner_endpoint
  has_many :partner_deliveries, dependent: :delete_all

  validates :event_type, inclusion: { in: PartnerEndpoint::EVENT_TYPES }
  validates :state, inclusion: { in: STATES }

  scope :pending, -> { where(state: "pending") }
  scope :dead, -> { where(state: "dead") }
  scope :for_order, ->(order_id) { where(order_id: order_id).order(:id) }

  after_create :notify_feed

  # The body partners receive: the event's envelope around the payload recorded with it.
  def envelope
    { id: public_id, type: event_type, created_at: created_at.utc.iso8601(3), data: payload }
  end

  def public_id = "evt_#{id}"

  def as_staff_json
    { id: id, public_id: public_id, order_id: order_id, customer_id: customer_id, event_type: event_type, state: state,
      attempts: attempts, next_attempt_at: (next_attempt_at if state == "pending"), delivered_at: delivered_at,
      last_error: last_error, created_at: created_at }
  end

  private

  def notify_feed
    conn = self.class.connection
    conn.execute("SELECT pg_notify(#{conn.quote(CHANNEL)}, #{conn.quote(id.to_s)})")
  end
end
