# Delivery slots (docs/runbooks/delivery-slots.md): the evening booking of submitted orders onto van runs,
# and each depot's manifest. Operator tasks run tagged task:deliveries:<task>.
namespace :deliveries do
  desc "Book every submitted order without a van run onto its next run"
  task book: :environment do
    Crateline.as_operator("task:deliveries:book") do
      booked, unbooked = Deliveries::Slots.book_submitted!(by: Crateline::Current.actor)
      booked.group_by(&:delivery_slot).each do |slot, bookings|
        puts "#{slot.label} #{bookings.first.deliver_on}: #{bookings.size} order(s)"
      end
      unbooked.each { |order, reason| puts "NOT BOOKED #{order.reference}: #{reason}" }
      puts "#{booked.size} booked, #{unbooked.size} not booked"
    end
  end

  desc "Print a depot's manifest: deliveries:manifest[MAIN,YYYY-MM-DD]"
  task :manifest, %i[depot on] => :environment do |_t, args|
    depot = Depot.find_by(code: args[:depot].to_s.upcase) or abort "deliveries: no depot #{args[:depot].inspect}"
    puts Deliveries::Manifest.new(depot, on: Crateline.task_date(args[:on])).text
  end

  desc "Move a region to another depot from a date: deliveries:move_region[east,EAST,YYYY-MM-DD]"
  task :move_region, %i[region depot on] => :environment do |_t, args|
    depot = Depot.find_by(code: args[:depot].to_s.upcase) or abort "deliveries: no depot #{args[:depot].inspect}"
    row = DepotRegion.move!(args[:region], to: depot, on: Crateline.task_date(args[:on]))
    puts "#{row.region}: #{depot.code} from #{row.from_on}"
  end
end
