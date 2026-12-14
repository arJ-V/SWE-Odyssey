module Credit
  # Placing and lifting credit holds (ADR 0008). A hold is two writes in one transaction: the CreditHold
  # row that says why, and customers.status, the switch the rest of the system reads (invoicing skips
  # customers on hold, ADR 0007; the staff console and the API show the status). Lifting a hold queues
  # the invoices its orders were waiting for.
  #
  # `by` is the actor recorded on the hold: the staff key, the job or the import that placed or lifted
  # it (Crateline::Actor's forms).
  module Holds
    class NotAllowed < StandardError; end

    module_function

    # Puts `customer` on hold. A customer already on hold keeps its open hold, which is returned
    # unchanged; a closed customer cannot be held.
    def place!(customer, reason:, by:, note: nil, review_on: nil, at: Time.current)
      raise NotAllowed, "#{customer.account_code} is closed" if customer.status == "closed"

      CreditHold.transaction do
        existing = CreditHold.current.find_by(customer_id: customer.id)
        next existing if existing

        hold = CreditHold.create!(customer: customer, reason: reason.to_s, note: note, review_on: review_on,
                                  placed_at: at, placed_by: by)
        set_status(customer.id, from: %w[active], to: "on_hold", at: at)
        hold
      end
    rescue ActiveRecord::RecordNotUnique
      # Another request held the customer between our look and our insert: theirs stands.
      CreditHold.current.find_by!(customer_id: customer.id)
    end

    # Lifts `hold`. The customer becomes active again and its submitted orders that were never invoiced
    # are queued for invoicing.
    def release!(hold, by:, note: nil, at: Time.current)
      CreditHold.transaction do
        hold.lock!
        raise NotAllowed, "hold #{hold.id} was lifted #{hold.released_at.to_date.iso8601}" unless hold.current?

        hold.update!(released_at: at, released_by: by, release_note: note)
        set_status(hold.customer_id, from: %w[on_hold], to: "active", at: at)
        queue_held_invoices(hold.customer_id)
        hold
      end
    end

    # Lifts the open hold of `customer`, if it has one.
    def release_customer!(customer, by:, note: nil, at: Time.current)
      hold = CreditHold.current.find_by(customer_id: customer.id)
      hold && release!(hold, by: by, note: note, at: at)
    end

    # The status switch, for every reader at once (one statement, whatever else holds the row's lock).
    def set_status(customer_id, from:, to:, at:)
      Customer.where(id: customer_id, status: from).update_all(status: to, updated_at: at)
    end

    # Orders submitted while the customer was on hold and never invoiced (Invoices::Issue skips them).
    def queue_held_invoices(customer_id)
      ids = Order.where(customer_id: customer_id, status: %w[submitted picking shipped]).where.missing(:invoice).order(:id).pluck(:id)
      ids.each { |id| IssueInvoiceJob.enqueue(order_id: id) }
      ids.size
    end
  end
end
