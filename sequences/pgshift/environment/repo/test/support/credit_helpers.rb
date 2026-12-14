# Helpers for the credit control and import tests: invoices of a given age, balances, and CSV files.
require "tempfile"

module CreditHelpers
  # An issued invoice of `account_code`, due `overdue_days` days before `today` (negative: not yet due).
  def overdue_invoice(account_code: "ALD-0001", overdue_days: 10, today: Date.current, lines: 1)
    issued_at = Time.utc(today.year, today.month, today.day, 9) - ((30 + overdue_days) * 86_400)
    make_order(account_code: account_code, status: "submitted", lines: lines, invoiced: true, issued_at: issued_at).invoice
  end

  def customer(code = "ALD-0001") = Customer.find_by!(account_code: code)

  # A balance cache row as the nightly refresh would write it.
  def balance!(customer, outstanding:, overdue: 0, oldest_due_on: nil)
    CustomerBalance.where(customer_id: customer.id).delete_all
    CustomerBalance.create!(customer: customer, outstanding_cents: outstanding, overdue_cents: overdue,
                            oldest_due_on: oldest_due_on, refreshed_at: Time.current)
  end

  # A CSV file with `lines` (strings), removed after the test.
  def csv_file(*lines, name: "import")
    file = Tempfile.new([name, ".csv"])
    file.write(lines.join("\n") + "\n")
    file.close
    (@csv_files ||= []) << file
    file.path
  end

  def letter!(customer, stage:, sent_on:)
    DunningLetter.create!(customer: customer, stage: stage, sent_on: sent_on, overdue_cents: 5_000, outstanding_cents: 5_000,
                          sent_by: "job:DunningLettersJob")
  end

  def audit_events_for(table, id) = AuditEvent.for_subject(table, id).to_a
end
