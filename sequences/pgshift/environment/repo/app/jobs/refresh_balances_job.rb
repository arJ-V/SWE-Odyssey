# Rebuilds credit control's balance cache (Credit::RefreshBalances); queued every night at 01:00 by the
# scheduler, and by `bin/rails crateline:balances`.
class RefreshBalancesJob < ApplicationJob
  def perform
    Credit::RefreshBalances.call
  end
end
