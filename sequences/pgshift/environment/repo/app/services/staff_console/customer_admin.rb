module StaffConsole
  # Opening, changing, closing and reopening customer accounts from the console. Changes are the
  # customer's own updates, so the audit trail records each with the staff key's actor.
  #
  # Closing an account: refused while it owes money (the balance credit control last refreshed, read on
  # the primary) or has orders not yet shipped or cancelled; it then revokes the customer's keys and
  # pauses its partner endpoint. Reopening makes it active again; keys are issued afresh.
  module CustomerAdmin
    class Refused < StandardError; end

    OPEN_ORDER_STATUSES = %w[draft submitted picking].freeze

    module_function

    # The next free account code for a trading name: its first three letters and a running number.
    def next_account_code(name)
      letters = name.to_s.upcase.gsub(/[^A-Z]/, "")
      raise Refused, "a trading name needs letters" if letters.empty?

      prefix = letters[0, 3].ljust(3, "X")

      highest = Customer.where("account_code LIKE ?", "#{prefix}-%").maximum(:account_code)
      number = highest ? highest.split("-").last.to_i + 1 : Customer.maximum(:id).to_i + 1
      format("%s-%04d", prefix, number)
    end

    def open!(attributes)
      attrs = attributes.to_h.symbolize_keys
      attrs[:account_code] = next_account_code(attrs[:name]) if attrs[:account_code].blank?
      Customer.create!(attrs.merge(status: "active"))
    end

    def close!(customer, by:, reason:)
      raise Refused, "#{customer.account_code} is already closed" if customer.status == "closed"

      owed = CustomerBalance.for(customer).outstanding_cents
      raise Refused, "#{customer.account_code} owes #{owed} pence" if owed.positive?

      open_orders = Order.where(customer_id: customer.id, status: OPEN_ORDER_STATUSES).count
      raise Refused, "#{customer.account_code} has #{open_orders} open order(s)" if open_orders.positive?

      Customer.transaction do
        customer.api_keys.each { |key| Keys.revoke!(key, by: by, note: "account closed: #{reason}") }
        PartnerEndpoint.find_by(customer_id: customer.id)&.pause!("account closed")
        customer.update!(status: "closed")
      end
      customer
    end

    def reopen!(customer)
      raise Refused, "#{customer.account_code} is not closed" unless customer.status == "closed"

      customer.update!(status: "active")
      customer
    end
  end
end
