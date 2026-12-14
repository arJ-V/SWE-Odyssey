# Credit control's operator tasks (ADR 0008): the dunning run and its preview, the hold review, placing
# and lifting holds by account code, courtesy letters, printing, and the aged-debt list as CSV. The
# scheduler queues the jobs; these run the same code at once, tagged with the operator's actor.

module Crateline
  # Runs `block` with the audit actor `actor` (Crateline::Actor), as a request or a job would.
  def self.as_operator(actor)
    Actor.tag!(actor)
    yield
  ensure
    Actor.reset!
  end

  def self.task_date(value)
    value.present? ? Date.iso8601(value) : Date.current
  rescue Date::Error
    abort "not a date (YYYY-MM-DD): #{value}"
  end
end

namespace :credit do
  desc "Send this week's dunning letters now (Credit::Dunning) and print them: credit:dunning[YYYY-MM-DD]"
  task :dunning, [:on] => :environment do |_t, args|
    day = Crateline.task_date(args[:on])
    Crateline.as_operator("task:credit:dunning") do
      letters = Credit::Dunning.new(today: day).run!(by: Crateline::Current.actor)
      printed = Credit::LetterPrinting.call(letters)
      letters.group_by(&:stage).sort.each { |stage, list| puts "  #{stage}: #{list.size}" }
      puts "dunning #{day.iso8601}: #{letters.size} letter(s), #{printed} printed"
    end
  end

  desc "What a dunning run would send, without sending it: credit:dunning_preview[YYYY-MM-DD]"
  task :dunning_preview, [:on] => :environment do |_t, args|
    day = Crateline.task_date(args[:on])
    plan = Credit::Dunning.new(today: day).plan
    plan.each do |p|
      puts format("%-9s %-8s %10.2f overdue since %s  %s", p.customer.account_code, p.stage, p.overdue_cents / 100.0,
                  p.oldest_due_on.iso8601, p.customer.name)
    end
    puts "dunning preview #{day.iso8601}: #{plan.size} letter(s)"
  end

  desc "Courtesy letters for invoices due in the coming week (Credit::StatementReminders)"
  task :reminders, [:on] => :environment do |_t, args|
    day = Crateline.task_date(args[:on])
    Crateline.as_operator("task:credit:reminders") do
      added = Credit::StatementReminders.call(today: day, by: Crateline::Current.actor)
      puts "reminders #{day.iso8601}: #{added} courtesy letter(s)"
    end
  end

  desc "Print every unprinted letter to CRATELINE_PRINT_DIR (Credit::LetterPrinting)"
  task print_letters: :environment do
    puts "print: #{Credit::LetterPrinting.call} letter(s)"
  end

  desc "The nightly hold review now (Credit::HoldReview): lifts over-limit holds, lists the rest"
  task :holds_review, [:on] => :environment do |_t, args|
    day = Crateline.task_date(args[:on])
    Crateline.as_operator("task:credit:holds_review") do
      result = Credit::HoldReview.call(today: day, by: Crateline::Current.actor)
      result.lifted.each { |h| puts "lifted    #{h.customer.account_code} (#{h.reason}, placed #{h.placed_at.to_date.iso8601})" }
      result.due_for_review.each { |h| puts "review    #{h.customer.account_code} (#{h.reason}, review on #{h.review_on.iso8601})" }
      result.candidates.each { |c| puts format("candidate %-9s %10.2f overdue  %s  %s", c.account_code, c.overdue_cents / 100.0, c.why.join('; '), c.name) }
      puts "holds review #{day.iso8601}: #{result.lifted.size} lifted, #{result.due_for_review.size} due for review, #{result.candidates.size} candidate(s)"
    end
  end

  desc "Put a customer on hold: credit:hold[ACCOUNT-CODE,reason,note]"
  task :hold, %i[account_code reason note] => :environment do |_t, args|
    abort "usage: bin/rails 'credit:hold[ALD-0001,manual,why]'" unless args[:account_code] && args[:reason]
    abort "reason must be one of #{CreditHold::REASONS.join(', ')}" unless CreditHold::REASONS.include?(args[:reason])
    customer = Customer.find_by!(account_code: args[:account_code].upcase)
    Crateline.as_operator("task:credit:hold") do
      hold = Credit::Holds.place!(customer, reason: args[:reason], note: args[:note], by: Crateline::Current.actor)
      puts "hold #{hold.id}: #{customer.account_code} #{customer.name} on hold (#{hold.reason}) since #{hold.placed_at.iso8601}"
    end
  rescue Credit::Holds::NotAllowed => e
    abort "hold: #{e.message}"
  end

  desc "Lift a customer's hold: credit:release[ACCOUNT-CODE,note]"
  task :release, %i[account_code note] => :environment do |_t, args|
    abort "usage: bin/rails 'credit:release[ALD-0001,paid in full]'" unless args[:account_code]
    customer = Customer.find_by!(account_code: args[:account_code].upcase)
    Crateline.as_operator("task:credit:release") do
      hold = Credit::Holds.release_customer!(customer, by: Crateline::Current.actor, note: args[:note])
      abort "release: #{customer.account_code} has no open hold" unless hold
      puts "hold #{hold.id}: lifted for #{customer.account_code} #{customer.name}"
    end
  end

  desc "The aged-debt list as CSV (Credit::AgedDebt): credit:aged_debt[path,region]"
  task :aged_debt, %i[path region] => :environment do |_t, args|
    path = args[:path].presence || "tmp/aged-debt-#{Date.current.iso8601}.csv"
    lines = Credit::AgedDebt.new(region: args[:region]).all
    buckets = Credit::OpenInvoices::BUCKETS.map(&:first)
    File.open(path, "w") do |csv|
      csv << Imports::CsvFile.line(%w[account_code name region status credit_limit outstanding overdue] + buckets + %w[hold last_letter balance_at])
      lines.each do |l|
        csv << Imports::CsvFile.line([l.account_code, l.name, l.region, l.status, l.credit_limit_cents / 100.0, l.outstanding_cents / 100.0,
                l.overdue_cents / 100.0, *buckets.map { |b| l.buckets.fetch(b) / 100.0 }, l.hold_reason, l.last_letter,
                l.refreshed_at&.iso8601])
      end
    end
    puts "aged debt: #{lines.size} customer(s) to #{path}"
  end
end

namespace :credit do
  desc "The credit-limit review: suggested limits for every active customer (CSV to PATH_OUT=)"
  task :limit_review, [:on] => :environment do |_t, args|
    review = Credit::LimitReview.new(today: Crateline.task_date(args[:on]))
    changes = review.changes
    changes.each do |s|
      puts format("%-9s %10.2f -> %10.2f  %s  %s", s.account_code, s.credit_limit_cents / 100.0, s.suggested_cents / 100.0, s.why, s.name)
    end
    if ENV["PATH_OUT"].present?
      File.open(ENV["PATH_OUT"], "w") do |f|
        f << Imports::CsvFile.line(%w[account_code name limit suggested busiest_month days_late held outstanding why])
        changes.each do |s|
          f << Imports::CsvFile.line([s.account_code, s.name, s.credit_limit_cents / 100.0, s.suggested_cents / 100.0,
                                      s.busiest_month_cents / 100.0, s.average_days_late, s.held, s.outstanding_cents / 100.0, s.why])
        end
      end
    end
    puts "limit review: #{changes.size} change(s) suggested"
  end

  desc "How the dunning runs did: letters by stage and what was paid within two weeks: credit:dunning_report[from,to]"
  task :dunning_report, %i[from to] => :environment do |_t, args|
    report = Credit::DunningReport.new(from: Crateline.task_date(args[:from].presence || (Date.current - 56).iso8601),
                                       to: Crateline.task_date(args[:to]))
    report.runs.each do |run|
      stages = run.by_stage.sort.map { |stage, n| "#{stage} #{n}" }.join(", ")
      puts format("%s  %4d letter(s) (%s)  asked %10.2f  paid %10.2f (%5.1f%%)", run.sent_on.iso8601, run.letters, stages,
                  run.asked_cents / 100.0, run.paid_cents / 100.0, run.paid_share)
    end
    totals = report.totals
    puts "dunning report: #{totals[:runs]} run(s), #{totals[:letters]} letter(s)"
  end
end
