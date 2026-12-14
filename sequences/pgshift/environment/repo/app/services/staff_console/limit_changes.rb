module StaffConsole
  # Applies the quarterly credit-limit review (Credit::LimitReview) for the customers credit control
  # picked: each change is the customer's own audited update, with the staff key as its actor. A customer
  # whose suggestion is "no change", or that is not active any more, is skipped and reported.
  module LimitChanges
    Result = Struct.new(:applied, :skipped, keyword_init: true) do
      def as_json(*) = { applied: applied, skipped: skipped }
    end

    module_function

    def apply!(customer_ids, today: Date.current)
      ids = customer_ids.map(&:to_i).uniq
      suggestions = Credit::LimitReview.new(today: today).suggestions.index_by(&:customer_id)
      applied = []
      skipped = []
      ids.each do |id|
        s = suggestions[id]
        if s.nil?
          skipped << { customer_id: id, why: "not an active customer" }
        elsif !s.change?
          skipped << { customer_id: id, account_code: s.account_code, why: "the review suggests no change" }
        else
          Customer.find(id).update!(credit_limit_cents: s.suggested_cents)
          applied << { customer_id: id, account_code: s.account_code, from_cents: s.credit_limit_cents, to_cents: s.suggested_cents,
                       why: s.why }
        end
      end
      Result.new(applied: applied, skipped: skipped)
    end
  end
end
