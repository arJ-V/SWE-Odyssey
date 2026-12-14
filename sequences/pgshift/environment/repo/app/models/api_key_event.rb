# The staff console's key log (StaffConsole::Keys): a key issued, rotated or revoked, with the actor that
# did it. Never holds a token. Rows are only added.
class ApiKeyEvent < ApplicationRecord
  ACTIONS = %w[issue rotate revoke].freeze

  belongs_to :customer, optional: true

  validates :action, inclusion: { in: ACTIONS }
  validates :api_key_id, :label, :kind, :actor, presence: true

  scope :for_key, ->(id) { where(api_key_id: id).order(:created_at, :id) }
  scope :for_customer, ->(id) { where(customer_id: id).order(created_at: :desc, id: :desc) }

  def readonly? = persisted?

  def as_staff_json
    { id: id, api_key_id: api_key_id, customer_id: customer_id, label: label, kind: kind, action: action, actor: actor,
      note: note, created_at: created_at }
  end
end
