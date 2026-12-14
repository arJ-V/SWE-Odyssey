module Credit
  # The quarterly credit-limit review (`bin/rails credit:limit_review`): for every active customer, what
  # it bought and how it paid over the last six months, and the limit credit control's rules suggest.
  # Nothing is changed here: credit control raises or lowers limits in the staff console, where a
  # change is the customer's own audited update.
  #
  # The rules, as credit control applies them:
  # - a customer that paid on time (on average within PROMPT_DAYS of the due date) and whose busiest
  #   month came within HEADROOM of its limit is offered one step up the ladder;
  # - a customer that paid late on average, or has had a hold in the period, is offered one step down,
  #   never below its current balance;
  # - otherwise the limit stays.
  class LimitReview
    LADDER = [250_000, 500_000, 750_000, 1_000_000, 1_500_000, 2_000_000, 3_000_000].freeze
    PROMPT_DAYS = 3
    HEADROOM = 0.8
    MONTHS = 6

    Suggestion = Struct.new(:customer_id, :account_code, :name, :credit_limit_cents, :suggested_cents, :busiest_month_cents,
                            :average_days_late, :held, :outstanding_cents, :why, keyword_init: true) do
      def change? = suggested_cents != credit_limit_cents
      def as_json(*) = to_h
    end

    def initialize(today: Date.current)
      @today = today
      @from = (today << MONTHS).beginning_of_month
    end

    def suggestions
      customers = Customer.where(status: "active").order(:account_code).to_a
      ids = customers.map(&:id)
      busiest = busiest_months(ids)
      lateness = average_days_late(ids)
      held = CreditHold.where(customer_id: ids).where("placed_at >= ?", @from).distinct.pluck(:customer_id).to_set
      balances = CustomerBalance.where(customer_id: ids).pluck(:customer_id, :outstanding_cents).to_h
      customers.map do |c|
        suggest(c, busiest.fetch(c.id, 0), lateness[c.id], held.include?(c.id), balances.fetch(c.id, 0))
      end
    end

    def changes = suggestions.select(&:change?)

    private

    def suggest(customer, busiest, late, held, outstanding)
      limit = customer.credit_limit_cents
      suggested, why = if held || (late && late > PROMPT_DAYS)
                         [step(limit, -1, floor: outstanding), held ? "held in the period" : format("pays %.1f days late on average", late)]
                       elsif late && busiest >= limit * HEADROOM
                         [step(limit, +1), "pays on time and its busiest month used #{(busiest * 100.0 / [limit, 1].max).round}% of the limit"]
                       else
                         [limit, "no change"]
                       end
      Suggestion.new(customer_id: customer.id, account_code: customer.account_code, name: customer.name, credit_limit_cents: limit,
                     suggested_cents: suggested, busiest_month_cents: busiest, average_days_late: late&.round(1), held: held,
                     outstanding_cents: outstanding, why: why)
    end

    # The next rung of the ladder up or down from `limit`; down never goes below `floor`.
    def step(limit, direction, floor: 0)
      if direction.positive?
        LADDER.find { |rung| rung > limit } || limit
      else
        lower = LADDER.reverse.find { |rung| rung < limit } || limit
        lower >= floor ? lower : limit
      end
    end

    # Each customer's largest month of invoiced orders in the period.
    def busiest_months(ids)
      Invoice.where(customer_id: ids, issued_at: @from.beginning_of_day..@today.end_of_day).where.not(status: "void")
             .group(:customer_id, Arel.sql("date_trunc('month', issued_at)")).sum(:total_cents)
             .each_with_object(Hash.new(0)) { |((id, _), cents), out| out[id] = [out[id], cents].max }
    end

    # Days between due date and payment, averaged over the invoices paid in the period (early counts 0).
    def average_days_late(ids)
      Payment.joins(:invoice).where(customer_id: ids, received_on: @from..@today)
             .group("payments.customer_id")
             .average(Arel.sql("greatest(payments.received_on - invoices.due_on, 0)"))
             .transform_values(&:to_f)
    end
  end
end
