# Credit control's nightly hold review (Credit::HoldReview), queued by the scheduler at 01:30, after
# RefreshBalancesJob: lifts over-limit holds the figures now allow, and logs what is left for credit
# control (holds due for review, customers to consider holding), which the staff console lists too.
class CreditHoldsJob < ApplicationJob
  def perform(today: nil)
    day = today ? Date.iso8601(today) : Date.current
    result = Credit::HoldReview.call(today: day, by: Crateline::Current.actor)
    Rails.logger.info("credit holds #{day.iso8601}: #{result.lifted.size} lifted, #{result.due_for_review.size} due for review, " \
                      "#{result.candidates.size} candidate(s)")
    result.lifted.size
  end
end
