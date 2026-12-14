# Partner order events: every saved order is offered to the outbox (PartnerEvents::Recorder), inside the
# save's transaction, so an event exists exactly when its change was committed.
Rails.application.config.to_prepare do
  Order.after_save { |order| PartnerEvents::Recorder.after_save(order) }
end
