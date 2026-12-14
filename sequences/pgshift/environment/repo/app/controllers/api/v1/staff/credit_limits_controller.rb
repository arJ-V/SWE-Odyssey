module Api
  module V1
    module Staff
      # A customer's credit limit (ADR 0008): the limit with the balance it is measured against, changing
      # it, and its history. A change is the customer's own update, so the audit trail holds the history.
      class CreditLimitsController < BaseController
        MAX_CENTS = 10_000_000

        # GET /staff/customers/:customer_id/credit_limit
        def show
          balance = CustomerBalance.for(customer)
          render_data({ customer_id: customer.id, account_code: customer.account_code,
                        credit_limit_cents: customer.credit_limit_cents, outstanding_cents: balance.outstanding_cents,
                        headroom_cents: customer.credit_limit_cents - balance.outstanding_cents,
                        refreshed_at: balance.refreshed_at, history: history.first(10) })
        end

        # PUT /staff/customers/:customer_id/credit_limit {"credit_limit_cents": 750000}
        def update
          cents = Integer(params.require(:credit_limit_cents).to_s, exception: false)
          unless cents&.between?(0, MAX_CENTS)
            Crateline::Errors.raise!(:validation_failed, "credit_limit_cents must be a whole number from 0 to #{MAX_CENTS}",
                                     fields: { "credit_limit_cents" => ["is out of range"] })
          end
          before = customer.credit_limit_cents
          customer.update!(credit_limit_cents: cents)
          render_data({ customer_id: customer.id, account_code: customer.account_code, credit_limit_cents: cents,
                        previous_cents: before })
        end

        # GET /staff/customers/:customer_id/credit_limit/history: every change in the audit trail, newest first.
        def history_index
          render_data(history)
        end

        # POST /staff/credit_limits/apply {"customer_ids": [...]}: the review's suggestions for these customers.
        def apply
          ids = Array(params.require(:customer_ids))
          Crateline::Errors.raise!(:bad_request, "at most 500 customers at once", fields: { "customer_ids" => ["are too many"] }) if ids.size > 500
          render_data(StaffConsole::LimitChanges.apply!(ids).as_json)
        end

        private

        def history
          AuditEvent.for_subject("customers", customer.id).to_a.reverse.filter_map do |e|
            changed = e.changes_made || {}
            next unless changed.key?("credit_limit_cents")

            { credit_limit_cents: changed["credit_limit_cents"], actor: e.actor, occurred_at: e.occurred_at, action: e.action }
          end
        end
      end
    end
  end
end
