# Courtesy letters for invoices falling due in the coming week (Credit::StatementReminders), queued by
# the scheduler on Thursdays at 06:00; printed with the dunning letters (Credit::LetterPrinting).
class StatementRemindersJob < ApplicationJob
  def perform(today: nil)
    day = today ? Date.iso8601(today) : Date.current
    added = Credit::StatementReminders.call(today: day, by: Crateline::Current.actor)
    Credit::LetterPrinting.call(DunningLetter.unprinted.where(stage: "courtesy", sent_on: day).order(:id)) if added.positive?
    added
  end
end
