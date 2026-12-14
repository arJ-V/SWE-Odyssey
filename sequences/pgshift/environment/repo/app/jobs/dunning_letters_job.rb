# The weekly dunning run (Credit::Dunning), queued by the scheduler on Mondays at 06:00, after the
# night's balance refresh; then the new letters go to the print vendor (Credit::LetterPrinting).
# `today` (ISO 8601) reruns a missed Monday.
class DunningLettersJob < ApplicationJob
  def perform(today: nil)
    day = today ? Date.iso8601(today) : Date.current
    letters = Credit::Dunning.new(today: day).run!(by: Crateline::Current.actor)
    printed = Credit::LetterPrinting.call(letters)
    Rails.logger.info("dunning #{day.iso8601}: #{letters.size} letter(s), #{printed} printed")
    letters.size
  end
end
