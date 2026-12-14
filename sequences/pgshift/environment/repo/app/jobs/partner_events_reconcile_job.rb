# Queued by the scheduler every 10 minutes: records the order events that writes outside callbacks left
# out (PartnerEvents::Reconcile), and gives back claims that lapsed with a stopped feed.
class PartnerEventsReconcileJob < ApplicationJob
  def perform(hours: 6)
    recorded = PartnerEvents::Reconcile.call(since: Integer(hours).hours.ago)
    lapsed = OrderEvent.pending.where(claimed_until: ...Time.current).update_all(claimed_by: nil, claimed_until: nil)
    Rails.logger.info("partner events: #{recorded.size} recorded by reconcile, #{lapsed} lapsed claim(s) given back")
    recorded.size
  end
end
