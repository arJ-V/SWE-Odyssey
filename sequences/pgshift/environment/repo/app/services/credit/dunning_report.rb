module Credit
  # How the dunning runs are doing (`bin/rails credit:dunning_report`, credit control's Monday meeting):
  # for each run in a period, the letters by stage and how much of what they asked for was paid within
  # PAID_WITHIN days of the letter. "Paid" is an invoice the letter listed that is no longer issued.
  class DunningReport
    PAID_WITHIN = 14

    Run = Struct.new(:sent_on, :letters, :by_stage, :asked_cents, :paid_cents, :customers_paid, keyword_init: true) do
      def paid_share = asked_cents.zero? ? 0.0 : (paid_cents * 100.0 / asked_cents).round(1)
      def as_json(*) = to_h.merge(sent_on: sent_on.iso8601, paid_share: paid_share)
    end

    def initialize(from:, to: Date.current)
      @from = from
      @to = to
    end

    def runs
      letters = DunningLetter.dunning.where(sent_on: @from..@to).order(:sent_on, :id).to_a
      return [] if letters.empty?

      invoices = Invoice.where(number: letters.flat_map(&:invoice_numbers).uniq).pluck(:number, :total_cents, :status, :updated_at)
                        .to_h { |number, total, status, at| [number, [total, status, at]] }
      letters.group_by(&:sent_on).map do |day, group|
        asked = paid = 0
        payers = 0
        group.each do |letter|
          settled = letter.invoice_numbers.filter_map do |number|
            total, status, at = invoices[number]
            next unless total

            asked += total
            total if status == "paid" && at && at.to_date <= day + PAID_WITHIN
          end
          paid += settled.sum
          payers += 1 if settled.any?
        end
        Run.new(sent_on: day, letters: group.size, by_stage: group.map(&:stage).tally, asked_cents: asked, paid_cents: paid,
                customers_paid: payers)
      end
    end

    # The period's totals over every run.
    def totals
      all = runs
      { runs: all.size, letters: all.sum(&:letters), asked_cents: all.sum(&:asked_cents), paid_cents: all.sum(&:paid_cents),
        by_stage: all.map(&:by_stage).reduce({}) { |acc, h| acc.merge(h) { |_, a, b| a + b } } }
    end
  end
end
