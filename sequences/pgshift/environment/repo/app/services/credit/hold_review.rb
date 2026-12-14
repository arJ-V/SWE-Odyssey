module Credit
  # Credit control's nightly review of holds (CreditHoldsJob, after the balance refresh):
  #
  # - lifts each over-limit hold whose customer is back within its limit with nothing long overdue;
  # - lists open holds whose review date has come, for credit control to decide;
  # - lists the customers credit control should consider holding: long overdue or over the limit.
  #
  # Only over-limit holds clear themselves. A hold for any other reason is a person's decision and is
  # lifted by a person (the staff console, `bin/rails credit:release`).
  class HoldReview
    # Overdue for this long, with at least this share of the limit overdue, makes a candidate.
    OVERDUE_DAYS = 60
    OVERDUE_SHARE = 0.5
    # Over the limit by more than this makes a candidate.
    OVER_LIMIT_SHARE = 1.1

    Candidate = Struct.new(:customer_id, :account_code, :name, :region, :credit_limit_cents, :outstanding_cents,
                           :overdue_cents, :oldest_due_on, :why, keyword_init: true) do
      def as_json(*) = to_h.merge(oldest_due_on: oldest_due_on&.iso8601)
    end

    Result = Struct.new(:lifted, :due_for_review, :candidates, keyword_init: true)

    def self.call(today: Date.current, by: Crateline::Current.actor) = new(today: today, by: by).call

    def initialize(today: Date.current, by: nil)
      @today = today
      @by = by
    end

    def call
      lifted = clearable.map { |hold| Holds.release!(hold, by: @by, note: "back within the credit limit") }
      Result.new(lifted: lifted, due_for_review: CreditHold.due_for_review(@today).includes(:customer).order(:review_on).to_a,
                 candidates: candidates)
    end

    # Active customers with an open balance that credit control should consider holding, worst first.
    def candidates
      rows = balances.where(customers: { status: "active" })
                     .where("b.overdue_cents > 0 OR b.outstanding_cents > customers.credit_limit_cents")
                     .pluck("customers.id", "customers.account_code", "customers.name", "customers.region",
                            "customers.credit_limit_cents", "b.outstanding_cents", "b.overdue_cents", "b.oldest_due_on")
      rows.filter_map do |id, code, name, region, limit, outstanding, overdue, oldest|
        why = reasons(limit, outstanding, overdue, oldest)
        next if why.empty?

        Candidate.new(customer_id: id, account_code: code, name: name, region: region, credit_limit_cents: limit,
                      outstanding_cents: outstanding, overdue_cents: overdue, oldest_due_on: oldest, why: why)
      end.sort_by { |c| [-c.overdue_cents, c.account_code] }
    end

    private

    def balances
      Customer.joins("JOIN customer_balances b ON b.customer_id = customers.id")
    end

    def reasons(limit, outstanding, overdue, oldest)
      why = []
      if oldest && oldest <= @today - OVERDUE_DAYS && overdue >= limit * OVERDUE_SHARE
        why << "overdue since #{oldest.iso8601}"
      end
      why << "over the limit" if limit.positive? && outstanding > limit * OVER_LIMIT_SHARE
      why
    end

    # Open over-limit holds whose customer now owes no more than its limit and nothing long overdue.
    def clearable
      CreditHold.current.where(reason: CreditHold::SELF_CLEARING).includes(:customer).select do |hold|
        balance = CustomerBalance.for(hold.customer)
        balance.outstanding_cents <= hold.customer.credit_limit_cents &&
          (balance.oldest_due_on.nil? || balance.oldest_due_on > @today - OVERDUE_DAYS)
      end
    end
  end
end
