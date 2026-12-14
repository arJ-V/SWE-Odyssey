module Credit
  # Courtesy letters (StatementRemindersJob, Thursdays): a customer whose invoices fall due in the next
  # week, with nothing overdue yet, is sent a short list of them. Customers already in the dunning
  # cycle, on hold or closed are left to it. At most one courtesy letter a week per customer.
  class StatementReminders
    WINDOW_DAYS = 7
    MIN_DUE_CENTS = 10_000

    def self.call(today: Date.current, by: Crateline::Current.actor) = new(today).call(by: by)

    def initialize(today)
      @today = today
    end

    def due_soon
      open = OpenInvoices.new(as_of: @today).by_customer
      recent = DunningLetter.where(stage: "courtesy", sent_on: (@today - WINDOW_DAYS + 1)..@today).select(:customer_id)
      customers = Customer.where(id: open.keys, status: "active").where.not(id: recent).index_by(&:id)
      customers.values.sort_by(&:account_code).filter_map do |customer|
        rows = open.fetch(customer.id)
        next if rows.any? { |r| r.overdue?(@today) }

        due = rows.select { |r| r.due_on <= @today + WINDOW_DAYS }
        next if due.sum(&:open_cents) < MIN_DUE_CENTS

        [customer, due, rows.sum(&:open_cents)]
      end
    end

    def call(by:)
      now = Time.current
      rows = due_soon.map do |customer, due, outstanding|
        { customer_id: customer.id, stage: "courtesy", sent_on: @today, overdue_cents: 0, outstanding_cents: outstanding,
          oldest_due_on: due.map(&:due_on).min, invoice_numbers: due.map(&:number), sent_by: by, created_at: now, updated_at: now }
      end
      return 0 if rows.empty?

      DunningLetter.insert_all(rows, unique_by: :index_dunning_letters_once_a_day).rows.size
    end
  end
end
