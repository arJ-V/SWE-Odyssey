# The warehouse's operator tasks (ADR 0009): the morning's wave planning (the scheduler runs
# warehouse:plan_waves at 05:30), the fortnightly stock count import, and the replenishment list for the
# buying team. Each runs tagged with the operator's actor (task:warehouse:<task>, or import:<file>).
namespace :warehouse do
  desc "Plan today's pick waves for every region (or one): warehouse:plan_waves[region,YYYY-MM-DD]"
  task :plan_waves, %i[region pick_on] => :environment do |_t, args|
    regions = args[:region].present? ? [args[:region]] : Customer::REGIONS
    pick_on = Crateline.task_date(args[:pick_on])
    Crateline.as_operator("task:warehouse:plan_waves") do
      regions.each do |region|
        plan = Warehouse::WavePlanner.call(region: region, pick_on: pick_on, cutoff_at: Time.current, by: Crateline::Current.actor)
        plan.waves.each { |w| puts "  #{w.reference}: #{w.orders_count} orders, #{w.lines_count} lines, #{w.cases_count} cases" }
        puts "#{region}: #{plan.waves.size} wave(s), #{plan.orders} order(s); #{plan.held.size} held (customer on hold)"
      end
    end
  rescue ArgumentError => e
    abort "warehouse: #{e.message}"
  end

  desc "Print a wave's sheet: warehouse:sheet[W-20261201-N1]"
  task :sheet, [:reference] => :environment do |_t, args|
    wave = PickWave.find_by(reference: args[:reference]) or abort "warehouse: no wave #{args[:reference].inspect}"
    puts Warehouse::WaveSheet.new(wave).text
  end

  desc "Import a stock count: warehouse:stock_count[path,YYYY-MM-DD counted] (CHECK=1 reports without applying)"
  task :stock_count, %i[path counted_on] => :environment do |_t, args|
    abort "usage: bin/rails 'warehouse:stock_count[path/to/stock-count.csv,2026-11-22]'" unless args[:path]
    Crateline.as_operator("import:#{File.basename(args[:path])}") do
      result = Warehouse::StockFileImport.call(args[:path], counted_on: Crateline.task_date(args[:counted_on]),
                                                            by: Crateline::Current.actor, check: ENV["CHECK"].present?)
      result.corrections.each { |c| puts format("  %-10s %5d -> %5d (%+d)", c[:sku], c[:was], c[:counted], c[:delta]) }
      result.problems.each { |p| warn "  line #{p['line'] || '-'} #{p['sku']}: #{p['message']}" }
      puts result.summary
    end
  rescue Imports::CsvFile::Invalid, Warehouse::StockFileImport::Refused => e
    abort "warehouse: #{e.message}"
  end

  desc "Print the blind stock count sheet as CSV: warehouse:count_sheet[aisle] (all aisles without one)"
  task :count_sheet, [:aisle] => :environment do |_t, args|
    print Warehouse::CountSheet.call(aisle: args[:aisle].presence)
  end

  desc "The replenishment list as CSV on stdout: warehouse:replenishment[YYYY-MM-DD]"
  task :replenishment, [:on] => :environment do |_t, args|
    lines = Warehouse::Replenishment.call(today: Crateline.task_date(args[:on]))
    print Imports::CsvFile.line(%w[sku title bin on_hand reserved available reorder_level daily_cases days_left order_cases reason])
    lines.each do |l|
      print Imports::CsvFile.line([l.sku, l.title, l.bin, l.on_hand, l.reserved, l.available, l.reorder_level, l.daily_cases,
                                   l.days_left, l.order_cases, l.reason])
    end
  end
end
