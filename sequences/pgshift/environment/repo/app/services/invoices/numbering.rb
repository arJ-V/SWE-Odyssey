module Invoices
  # Invoice numbers: INV-<year>-<6 digits>, gapless within a year (ADR 0007). Callers hold the
  # numbering lock (Crateline::Locks) until the invoice is saved.
  module Numbering
    PATTERN = /\AINV-(\d{4})-(\d{6})\z/

    module_function

    def format(year, sequence) = Kernel.format("INV-%04d-%06d", year, sequence)

    def parse(number)
      m = PATTERN.match(number.to_s) or raise ArgumentError, "not an invoice number: #{number.inspect}"
      [m[1].to_i, m[2].to_i]
    end

    def next_for(year)
      last = Invoice.where("number LIKE ?", "INV-#{year}-%").maximum(:number)
      format(year, last ? parse(last).last + 1 : 1)
    end
  end
end
