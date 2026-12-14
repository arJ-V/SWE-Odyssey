module Credit
  # The words of a dunning or courtesy letter (DunningLetter), as printed: the PDF the print vendor
  # posts and the staff console's GET /staff/dunning/:id/pdf. The letter is addressed to the customer
  # by the name it trades under, care of its contact; the figures are those the letter row recorded.
  class LetterText
    OPENINGS = {
      "courtesy" => ["The invoices below fall due in the coming week. If you have already arranged payment,",
                     "thank you, and please disregard this letter."],
      "reminder" => ["Our records show the invoices below are now overdue. Please arrange payment, or let",
                     "us know if there is a problem with any of them."],
      "final" => ["Despite our earlier reminder, the invoices below remain unpaid. Unless we receive payment",
                  "within 7 days, we may stop further deliveries to your account."],
      "stop" => ["The invoices below are more than two months overdue. Your account has been referred to our",
                 "credit control team, and deliveries may be held until it is brought up to date."]
    }.freeze

    TITLES = { "courtesy" => "PAYMENT DUE SOON", "reminder" => "PAYMENT REMINDER", "final" => "FINAL NOTICE",
               "stop" => "ACCOUNT REFERRED TO CREDIT CONTROL" }.freeze

    def self.lines(letter) = new(letter).lines

    def initialize(letter)
      @letter = letter
      @customer = letter.customer
    end

    def lines
      address + ["", TITLES.fetch(@letter.stage), "", "Dear #{@customer.contact_name.presence || 'Accounts Payable'},", ""] +
        OPENINGS.fetch(@letter.stage) + [""] + invoice_lines + [""] + totals + [""] + closing
    end

    private

    def address
      ["Crateline Wholesale - Credit Control", "Date: #{@letter.sent_on.strftime('%-d %B %Y')}", "",
       @customer.name, "#{@customer.legal_name}", "Account: #{@customer.account_code}"]
    end

    def invoice_lines
      invoices = Invoice.where(number: @letter.invoice_numbers).order(:due_on, :number).to_a
      header = format("%-16s %-10s %-10s %12s", "Invoice", "Issued", "Due", "Amount")
      [header] + invoices.map do |i|
        format("%-16s %-10s %-10s %12.2f", i.number, i.issued_at.to_date.iso8601, i.due_on.iso8601, i.total_cents / 100.0)
      end
    end

    def totals
      lines = []
      lines << format("Overdue: %.2f", @letter.overdue_cents / 100.0) unless @letter.courtesy?
      lines << format("Total outstanding on your account: %.2f", @letter.outstanding_cents / 100.0)
      lines
    end

    def closing
      ["Payments: bank transfer to Crateline Wholesale Ltd, quoting your account code and invoice numbers.",
       "Questions about an invoice: credit@crateline.example, or call credit control on 0161 496 0400.", "",
       "Yours sincerely,", "Credit Control, Crateline Wholesale"]
    end
  end
end
