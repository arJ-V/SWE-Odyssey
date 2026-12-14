module Credit
  # The weekly dunning run (DunningLettersJob, Mondays at 06:00; `bin/rails credit:dunning`): which
  # customers get a letter about their overdue invoices, and at which stage (ADR 0008).
  #
  # A customer is dunned when its overdue invoices, after a week's grace, come to at least
  # MIN_OVERDUE_CENTS. The stage follows the oldest of them: a reminder after GRACE_DAYS, a final
  # notice after FINAL_DAYS, a stop letter after STOP_DAYS. A letter is sent when the stage is higher
  # than the last letter's, or when the last letter is REPEAT_DAYS old. Closed customers, and customers
  # with an open dispute hold, are not dunned.
  #
  # `plan` says what a run would send (the staff console's preview); `run!` sends it: one letter row
  # per customer, idempotent for the day (a second run on the same day adds nothing).
  class Dunning
    GRACE_DAYS = 7
    FINAL_DAYS = 30
    STOP_DAYS = 60
    REPEAT_DAYS = 28
    MIN_OVERDUE_CENTS = 2_500

    Plan = Struct.new(:customer, :stage, :overdue_cents, :outstanding_cents, :oldest_due_on, :invoice_numbers, :last_stage,
                      :last_sent_on, keyword_init: true) do
      def as_json(*)
        { customer_id: customer.id, account_code: customer.account_code, name: customer.name, stage: stage,
          overdue_cents: overdue_cents, outstanding_cents: outstanding_cents, oldest_due_on: oldest_due_on.iso8601,
          invoice_numbers: invoice_numbers, last_stage: last_stage, last_sent_on: last_sent_on&.iso8601 }
      end
    end

    def self.stage_for(days_overdue)
      if days_overdue >= STOP_DAYS then "stop"
      elsif days_overdue >= FINAL_DAYS then "final"
      elsif days_overdue >= GRACE_DAYS then "reminder"
      end
    end

    def initialize(today: Date.current, customer_ids: nil)
      @today = today
      @customer_ids = customer_ids
    end

    def plan
      @plan ||= begin
        open = OpenInvoices.new(as_of: @today, customer_ids: @customer_ids).by_customer
        customers = Customer.where(id: open.keys).where.not(status: "closed").where.not(id: disputed).index_by(&:id)
        last = last_letters(customers.keys)
        customers.values.sort_by(&:account_code).filter_map do |customer|
          plan_for(customer, open.fetch(customer.id), last[customer.id])
        end
      end
    end

    # Sends the planned letters. Returns the letters added (none for a customer already sent one today).
    def run!(by:)
      return [] if plan.empty?

      now = Time.current
      rows = plan.map do |p|
        { customer_id: p.customer.id, stage: p.stage, sent_on: @today, overdue_cents: p.overdue_cents,
          outstanding_cents: p.outstanding_cents, oldest_due_on: p.oldest_due_on, invoice_numbers: p.invoice_numbers,
          sent_by: by, created_at: now, updated_at: now }
      end
      ids = DunningLetter.insert_all(rows, unique_by: :index_dunning_letters_once_a_day, returning: [:id]).rows.flatten
      DunningLetter.where(id: ids).includes(:customer).order(:id).to_a
    end

    private

    def plan_for(customer, rows, last)
      overdue = rows.select { |r| r.days_overdue(@today) >= GRACE_DAYS }
      overdue_cents = overdue.sum(&:open_cents)
      return if overdue.empty? || overdue_cents < MIN_OVERDUE_CENTS

      oldest = overdue.min_by(&:due_on)
      stage = self.class.stage_for(oldest.days_overdue(@today))
      return unless send?(stage, last)

      Plan.new(customer: customer, stage: stage, overdue_cents: overdue_cents, outstanding_cents: rows.sum(&:open_cents),
               oldest_due_on: oldest.due_on, invoice_numbers: overdue.map(&:number), last_stage: last&.stage,
               last_sent_on: last&.sent_on)
    end

    def send?(stage, last)
      return true if last.nil?
      return true if DunningLetter.rank(stage) > last.rank

      last.sent_on <= @today - REPEAT_DAYS
    end

    # The latest dunning letter of each customer (courtesy letters do not count).
    def last_letters(ids)
      DunningLetter.dunning.where(customer_id: ids).where(sent_on: ...@today)
                   .select("DISTINCT ON (customer_id) dunning_letters.*").order(:customer_id, sent_on: :desc, id: :desc)
                   .index_by(&:customer_id)
    end

    def disputed = CreditHold.current.where(reason: "dispute").select(:customer_id)
  end
end
