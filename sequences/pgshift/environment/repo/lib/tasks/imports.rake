# Operator imports: the ERP's customer export and the buying team's price lists. Each import is tagged
# with its file as the audit actor (import:<file>), as the bank's payments file is.
namespace :imports do
  desc "Import the ERP's customer export: imports:customers[path] (DRY_RUN=1 reports without saving)"
  task :customers, [:path] => :environment do |_t, args|
    abort "usage: bin/rails 'imports:customers[path/to/erp-customers.csv]'" unless args[:path]
    dry_run = ENV["DRY_RUN"].present?
    Crateline.as_operator("import:#{File.basename(args[:path])}") do
      result = Imports::ErpCustomers.call(args[:path], dry_run: dry_run, by: Crateline::Current.actor)
      result.changes.reject { |c| c.action == "unchanged" }.each { |c| puts "  #{c}" }
      result.errors.each { |e| warn "  #{e}" }
      puts result.summary
    end
  rescue Imports::CsvFile::Invalid => e
    abort "imports: #{e.message}"
  end

  desc "Import a price list as a draft: imports:price_list[path,YYYY-MM-DD effective]"
  task :price_list, %i[path effective_on] => :environment do |_t, args|
    abort "usage: bin/rails 'imports:price_list[path/to/prices.csv,2027-01-04]'" unless args[:path] && args[:effective_on]
    Crateline.as_operator("import:#{File.basename(args[:path])}") do
      result = Imports::PriceList.call(args[:path], effective_on: Crateline.task_date(args[:effective_on]), by: Crateline::Current.actor)
      result.warnings.each { |w| puts "  #{w}" }
      puts result.summary
    end
  rescue Imports::CsvFile::Invalid, Imports::PriceList::Refused => e
    abort "imports: #{e.message}"
  end

  desc "Apply every draft price list whose effective date has come (05:00 daily)"
  task apply_price_lists: :environment do
    ::PriceList.due.order(:effective_on, :id).each do |list|
      Crateline.as_operator("import:#{list.source_file}") do
        puts Imports::PriceListApply.call(list, by: Crateline::Current.actor).summary
      end
    end
    puts "price lists: #{::PriceList.drafts.count} draft(s) waiting"
  end

  desc "List the price lists, newest first"
  task price_lists: :environment do
    ::PriceList.order(effective_on: :desc, id: :desc).limit(20).each do |l|
      puts format("%-12s %-10s %-9s %5d item(s) %4d new  %s", l.reference, l.effective_on.iso8601, l.status, l.items_count,
                  l.new_products_count, l.source_file)
    end
  end
end

namespace :imports do
  desc "Write the ERP's on-stop file for holds changed since a day: imports:erp_holds[path,YYYY-MM-DD]"
  task :erp_holds, %i[path since] => :environment do |_t, args|
    abort "usage: bin/rails 'imports:erp_holds[path/to/on-stop.csv,2026-11-30]'" unless args[:path]
    since = Crateline.task_date(args[:since].presence || (Date.current - 1).iso8601)
    result = Imports::ErpHoldsExport.call(args[:path], since: since.beginning_of_day)
    puts "erp holds: #{result.rows} account(s) to #{result.path}"
  end

  desc "The changes a price list makes, as CSV for the buying team: imports:price_list_report[reference,path]"
  task :price_list_report, %i[reference path] => :environment do |_t, args|
    list = ::PriceList.find_by!(reference: args.fetch(:reference))
    path = args[:path].presence || "tmp/#{list.reference}.csv"
    File.open(path, "w") do |f|
      f << Imports::CsvFile.line(%w[sku title unit previous price change_percent new])
      list.items.each do |i|
        f << Imports::CsvFile.line([i.sku, i.title, i.unit, i.previous_cents && i.previous_cents / 100.0, i.price_cents / 100.0,
                                    i.change_percent, i.new_product? ? "Y" : ""])
      end
    end
    puts "#{list.reference}: #{list.items_count} item(s) to #{path}"
  end
end
