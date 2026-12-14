class CratelineClient
  # How orders and invoices show their customer: {"id", "account_code", "name"}.
  class CustomerRef < Model
    attribute :id, :integer
    attribute :account_code
    attribute :name

    def to_s = "#{account_code} #{name}"
  end

  # GET /customers/:id. A customer key sees only its own customer.
  class Customer < Model
    STATUSES = %w[active on_hold closed].freeze

    attribute :id, :integer
    attribute :account_code
    attribute :name
    attribute :legal_name
    attribute :email
    attribute :region
    attribute :contact_name
    attribute :contact_phone
    attribute :status
    attribute :credit_limit_cents, :integer
    # GET /customers/:id only: what the customer owes as of credit control's last balance refresh.
    attribute :outstanding_cents, :integer
    attribute :created_at, :time
    attribute :updated_at, :time

    def active? = status == "active"

    # The name to print on documents and screens: the name the customer trades under.
    def display_name = name

    # "Alder Foods (ALD-0001)"
    def label = "#{display_name} (#{account_code})"

    def ref = CustomerRef.new("id" => id, "account_code" => account_code, "name" => name)
  end

  class Product < Model
    attribute :id, :integer
    attribute :sku
    attribute :title
    attribute :unit
    attribute :price_cents, :integer
    attribute :active, :boolean

    def price = Money.format(price_cents)
  end

  class OrderLine < Model
    attribute :id, :integer
    attribute :product_id, :integer
    attribute :sku
    attribute :title
    attribute :quantity, :integer
    attribute :unit_price_cents, :integer
    attribute :line_total_cents, :integer
  end

  # GET /orders/:id (with lines) or a row of GET /orders (without).
  class Order < Model
    STATUSES = %w[draft submitted picking shipped cancelled].freeze

    attribute :id, :integer
    attribute :reference
    attribute :status
    attribute :placed_at, :time
    attribute :submitted_at, :time
    attribute :total_cents, :integer
    attribute :customer, CustomerRef
    attribute :updated_at, :time
    attribute :lines, [OrderLine]

    STATUSES.each { |s| define_method("#{s}?") { status == s } }

    # Whether the answer had the lines (lists leave them out).
    def lines? = key?("lines")
    def customer_name = customer&.name
    def total = Money.format(total_cents)
    def cases = Array(lines).sum(&:quantity)
  end

  class Invoice < Model
    STATUSES = %w[issued paid void].freeze

    attribute :id, :integer
    attribute :number
    attribute :status
    attribute :issued_at, :time
    attribute :due_on, :date
    attribute :total_cents, :integer
    attribute :order_id, :integer
    attribute :order_reference
    attribute :customer, CustomerRef
    attribute :downloaded_at, :time

    STATUSES.each { |s| define_method("#{s}?") { status == s } }

    # Issued and past its due date (the API's ?overdue=true, as of `today`).
    def overdue?(today = Date.today) = issued? && due_on && due_on < today
    def customer_name = customer&.name
    def total = Money.format(total_cents)
    def downloaded? = !downloaded_at.nil?
  end

  # One row of the audit trail (ADR 0005 in the main repository): what changed on one record.
  class AuditEvent < Model
    attribute :id, :integer
    attribute :subject_table
    attribute :subject_id, :integer
    attribute :action
    attribute :actor
    attribute :changed, :hash
    attribute :occurred_at, :time

    def changed_columns = changed.to_h.keys
  end

  # GET /staff/customers/:id/credit.
  class Credit < Model
    attribute :customer_id, :integer
    attribute :account_code
    attribute :status
    attribute :credit_limit_cents, :integer
    attribute :available_cents, :integer
    attribute :outstanding_cents, :integer
    attribute :overdue_cents, :integer
    attribute :oldest_due_on, :date
    attribute :last_payment_on, :date
    attribute :refreshed_at, :time

    def over_limit? = outstanding_cents.to_i > credit_limit_cents.to_i
    def overdue? = overdue_cents.to_i.positive?
  end

  class Flag < Model
    attribute :name
    attribute :enabled, :boolean
  end

  # GET /orders/:id/picking_list (staff): the lines to pick, and the sheet as text.
  class PickingList < Model
    attribute :order_id, :integer
    attribute :reference
    attribute :customer, CustomerRef
    attribute :lines, [:hash]
    attribute :text
  end

  # GET /reports/orders_by_region (staff): one row per region.
  class RegionReport < Model
    attribute :region
    attribute :orders, :integer
    attribute :revenue_cents, :integer
    attribute :lines, :integer
    attribute :cases, :integer
    attribute :weeks, [:hash]
    attribute :top_products, [:hash]

    def revenue = Money.format(revenue_cents)
  end
end
