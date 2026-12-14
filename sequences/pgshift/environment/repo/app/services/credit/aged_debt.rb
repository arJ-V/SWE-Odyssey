module Credit
  # The staff console's aged-debt view (GET /staff/aged_debt, `bin/rails credit:aged_debt`): every
  # customer with an open balance in credit control's cache, worst first, with its open invoices aged
  # into buckets as of today and its hold, if any. The balance and the buckets can differ by a day's
  # payments: the balance is the cache's ("as of refreshed_at"), the buckets are live.
  class AgedDebt
    Line = Struct.new(:customer_id, :account_code, :name, :region, :status, :credit_limit_cents, :outstanding_cents,
                      :overdue_cents, :refreshed_at, :buckets, :hold_reason, :last_letter, keyword_init: true) do
      def as_json(*) = to_h
    end

    def initialize(today: Date.current, region: nil, min_overdue_cents: 0)
      @today = today
      @region = region
      @min_overdue = min_overdue_cents.to_i
    end

    # One page of lines (Api::V1::BaseController#paginate's page and per).
    def page(page:, per:)
      ids = scope.offset((page - 1) * per).limit(per).pluck("customers.id")
      lines_for(ids)
    end

    def all = lines_for(scope.pluck("customers.id"))

    def count = scope.unscope(:order).count

    def totals
      scope.unscope(:order).pick(Arel.sql("count(*)"), Arel.sql("coalesce(sum(b.outstanding_cents), 0)"), Arel.sql("coalesce(sum(b.overdue_cents), 0)"))
           .then { |n, outstanding, overdue| { customers: n, outstanding_cents: outstanding.to_i, overdue_cents: overdue.to_i } }
    end

    private

    def scope
      s = Customer.joins("JOIN customer_balances b ON b.customer_id = customers.id").where("b.overdue_cents >= ?", @min_overdue)
      s = s.where(region: @region) if @region.present?
      s.order(Arel.sql("b.overdue_cents DESC, customers.account_code"))
    end

    def lines_for(ids)
      return [] if ids.empty?

      customers = Customer.where(id: ids).index_by(&:id)
      balances = CustomerBalance.where(customer_id: ids).index_by(&:customer_id)
      open = OpenInvoices.new(as_of: @today, customer_ids: ids).by_customer
      holds = CreditHold.current.where(customer_id: ids).pluck(:customer_id, :reason).to_h
      letters = DunningLetter.dunning.where(customer_id: ids).group(:customer_id).maximum(:sent_on)
      ids.map do |id|
        c = customers.fetch(id)
        b = balances.fetch(id)
        Line.new(customer_id: id, account_code: c.account_code, name: c.name, region: c.region, status: c.status,
                 credit_limit_cents: c.credit_limit_cents, outstanding_cents: b.outstanding_cents, overdue_cents: b.overdue_cents,
                 refreshed_at: b.refreshed_at, buckets: OpenInvoices.age(open.fetch(id, []), @today),
                 hold_reason: holds[id], last_letter: letters[id]&.iso8601)
      end
    end
  end
end
