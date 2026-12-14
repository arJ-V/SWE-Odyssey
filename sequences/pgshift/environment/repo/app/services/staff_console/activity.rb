module StaffConsole
  # One customer's history for the console, newest first: its changes and its orders' changes in the
  # audit trail, its keys' log, its credit holds and dunning letters. Each entry is
  # {at:, kind:, actor:, summary:, ref:}.
  class Activity
    KINDS = %w[account order key hold letter].freeze

    def initialize(customer, since: 90.days.ago, limit: 200)
      @customer = customer
      @since = since
      @limit = limit
    end

    def entries
      (account + orders + keys + holds + letters).sort_by { |e| [-e[:at].to_f, e[:kind]] }.first(@limit)
    end

    private

    def account
      AuditEvent.for_subject("customers", @customer.id).where(occurred_at: @since..).map do |e|
        { at: e.occurred_at, kind: "account", actor: e.actor, summary: "#{e.action}: #{describe(e.changes_made)}", ref: "customers/#{e.subject_id}" }
      end
    end

    def orders
      ids = Order.where(customer_id: @customer.id).where(updated_at: @since..).pluck(:id)
      return [] if ids.empty?

      AuditEvent.with_changes.where(subject_table: "orders", subject_id: ids, occurred_at: @since..).order(:id).filter_map do |e|
        changed = e.changes_made || {}
        next if e.action == "update" && !changed.key?("status")

        { at: e.occurred_at, kind: "order", actor: e.actor, summary: order_summary(e.action, changed), ref: "orders/#{e.subject_id}" }
      end
    end

    def keys
      ApiKeyEvent.where(customer_id: @customer.id, created_at: @since..).map do |e|
        { at: e.created_at, kind: "key", actor: e.actor, summary: "#{e.action} #{e.label}#{" (#{e.note})" if e.note}", ref: "keys/#{e.api_key_id}" }
      end
    end

    def holds
      CreditHold.for_customer(@customer.id).where(placed_at: @since..).flat_map do |h|
        list = [{ at: h.placed_at, kind: "hold", actor: h.placed_by, summary: "hold placed: #{h.reason}", ref: "holds/#{h.id}" }]
        list << { at: h.released_at, kind: "hold", actor: h.released_by, summary: "hold lifted", ref: "holds/#{h.id}" } if h.released_at
        list
      end
    end

    def letters
      DunningLetter.for_customer(@customer.id).where(sent_on: @since.to_date..).map do |l|
        { at: l.created_at, kind: "letter", actor: l.sent_by, summary: "#{l.stage} letter, #{l.overdue_cents} pence overdue", ref: "dunning/#{l.id}" }
      end
    end

    def order_summary(action, changed)
      return "order placed (#{changed['reference']})" if action == "insert"
      return "order deleted" if action == "delete"

      "order #{changed['status']}"
    end

    def describe(changed)
      return "" unless changed.is_a?(Hash)

      changed.except("updated_at", "created_at", "id").map { |k, v| "#{k} #{v}" }.join(", ").truncate(160)
    end
  end
end
