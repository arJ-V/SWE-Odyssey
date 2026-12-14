# Queued nightly at 03:15 by the scheduler: the outbox's retention (PartnerEvents::Pruner).
class PartnerEventsPruneJob < ApplicationJob
  def perform
    result = PartnerEvents::Pruner.call
    Rails.logger.info("partner events pruned: #{result[:events]} event(s), #{result[:deliveries]} attempt(s)")
    result
  end
end
