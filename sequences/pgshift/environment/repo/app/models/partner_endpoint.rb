require "securerandom"

# Where a customer's point-of-sale system takes our order events (the partner feed, bin/partner-feed): a
# URL, the secret deliveries are signed with (PartnerEvents::Signature), and the event types it wants
# (all of them when the list is empty). An endpoint that keeps failing is paused by the feed and resumed
# by staff in the console (/api/v1/staff/partner_endpoints).
class PartnerEndpoint < ApplicationRecord
  EVENT_TYPES = %w[order.created order.submitted order.updated order.picking order.shipped order.cancelled].freeze

  belongs_to :customer
  has_many :order_events, dependent: :restrict_with_error
  has_many :partner_deliveries, dependent: :delete_all

  validates :customer_id, uniqueness: true
  validates :url, presence: true, length: { maximum: 500 }
  validates :secret, presence: true
  validates :created_by, presence: true
  validate :url_is_http
  validate :event_types_known

  scope :active, -> { where(active: true) }
  scope :failing, -> { where.not(failing_since: nil) }

  def self.new_secret = "whsec_#{SecureRandom.hex(24)}"

  # The active endpoint of `customer_id`, if it takes `event_type`.
  def self.taking(customer_id, event_type)
    endpoint = active.find_by(customer_id: customer_id)
    endpoint if endpoint&.takes?(event_type)
  end

  def takes?(event_type) = event_types.empty? || event_types.include?(event_type)

  def pause!(reason)
    update!(active: false, paused_reason: reason.to_s.truncate(200))
  end

  def resume!
    update!(active: true, paused_reason: nil, failing_since: nil)
  end

  def rotate_secret!
    update!(secret: self.class.new_secret, secret_rotated_at: Time.current)
    secret
  end

  # What the staff console shows: never the secret, only its last four characters.
  def as_staff_json
    { id: id, customer_id: customer_id, account_code: customer.account_code, url: url, event_types: event_types,
      active: active, paused_reason: paused_reason, failing_since: failing_since, secret_hint: "...#{secret.last(4)}",
      secret_rotated_at: secret_rotated_at, created_by: created_by, created_at: created_at }
  end

  private

  def url_is_http
    uri = URI.parse(url.to_s)
    errors.add(:url, "must be an http(s) URL") unless uri.is_a?(URI::HTTP) && uri.host.present?
  rescue URI::InvalidURIError
    errors.add(:url, "is not a URL")
  end

  def event_types_known
    unknown = Array(event_types) - EVENT_TYPES
    errors.add(:event_types, "has unknown types: #{unknown.join(', ')}") if unknown.any?
  end
end
