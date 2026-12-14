module Api
  module V1
    module Staff
      # Credit control's view of a customer: limit, status and the cached balance (ADR 0008).
      class CreditController < BaseController
        def show
          balance = CustomerBalance.for(customer)
          render_data({ customer_id: customer.id, account_code: customer.account_code, status: customer.status,
                        credit_limit_cents: customer.credit_limit_cents,
                        available_cents: [customer.credit_limit_cents - balance.outstanding_cents, 0].max,
                        **balance.as_credit_json })
        end
      end
    end
  end
end
