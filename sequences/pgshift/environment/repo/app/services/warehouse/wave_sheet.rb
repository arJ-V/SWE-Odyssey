module Warehouse
  # A wave sheet (ADR 0009): the picking list a team takes onto the floor for a whole wave. It has two
  # parts:
  #
  # - the walk: every product of the wave once, in bin order (StockBin#pick_sequence; products without
  #   a bin last, by SKU), with the cases to pick and how they split between the wave's orders;
  # - the orders: each order of the wave with its customer and lines, which is what the packers check
  #   each crate against before it is sealed.
  #
  # The same content comes as data (`call`) and as the printable text (`text`), 100 columns wide.
  class WaveSheet
    WIDTH = 100

    def self.call(wave) = new(wave).call

    def initialize(wave)
      @wave = wave
    end

    def call
      { wave: @wave.as_staff_json, walk: walk, orders: orders, text: text }
    end

    # The products in walking order: [{bin, sku, title, unit, cases, stocked, orders: [{reference, cases}]}].
    def walk
      @walk ||= begin
        bins = StockBin.walk_order(lines.map(&:product_id).uniq)
        lines.group_by(&:product).map do |product, group|
          seq, bin = bins[product.id]
          { bin: bin, sequence: seq, sku: product.sku, title: product.title, unit: product.unit,
            cases: group.sum(&:quantity), picked: (group.sum(&:picked_quantity) if group.all?(&:picked?)),
            orders: group.map { |l| { reference: l.order.reference, cases: l.quantity } } }
        end.sort_by { |row| [row[:sequence] ? 0 : 1, row[:sequence] || 0, row[:sku]] }
      end
    end

    # The orders of the wave in the order they were submitted, each with its customer and lines.
    def orders
      @orders ||= lines.group_by(&:order).sort_by { |order, _| [order.submitted_at || order.placed_at, order.id] }.map do |order, group|
        { order_id: order.id, reference: order.reference, account_code: order.customer.account_code,
          customer: order.customer.name, submitted_at: order.submitted_at, crates: crates(group),
          lines: group.sort_by { |l| l.product.sku }.map do |l|
            { sku: l.product.sku, title: l.product.title, unit: l.product.unit, cases: l.quantity, picked: l.picked_quantity,
              short_reason: l.short_reason }
          end }
      end
    end

    def text
      out = header
      out << "" << "WALK (#{walk.size} products)" << rule
      walk.each do |row|
        out << format("%-9s %-10s %5d x %-12s %s", row[:bin] || "-", row[:sku], row[:cases], row[:unit], row[:title].to_s[0, 48])
        out << "          #{row[:orders].map { |o| "#{o[:reference]}:#{o[:cases]}" }.join('  ')}" if row[:orders].size > 1
      end
      out << "" << "ORDERS (#{orders.size})" << rule
      orders.each do |order|
        out << "#{order[:reference]}  #{order[:account_code]} #{order[:customer]}"
        out << "  submitted #{order[:submitted_at]&.utc&.strftime('%Y-%m-%d %H:%M')}  crates #{order[:crates]}"
        order[:lines].each do |l|
          out << format("  [ ] %-10s %5d x %-12s %s", l[:sku], l[:cases], l[:unit], l[:title].to_s[0, 52])
        end
        out << ""
      end
      out.join("\n")
    end

    private

    def lines
      @lines ||= @wave.wave_lines.includes(:product, order: :customer).to_a
    end

    def header
      w = @wave
      ["WAVE SHEET #{w.reference}  #{w.region.upcase}  pick #{w.pick_on.iso8601}",
       "Status: #{w.status}  cut-off #{w.cutoff_at.utc.strftime('%Y-%m-%d %H:%M')}  planned by #{w.planned_by}",
       "Orders #{w.orders_count}  lines #{w.lines_count}  cases #{w.cases_count}"]
    end

    def rule = "-" * WIDTH

    # Crates an order fills: about 12 cases to a crate, at least one.
    def crates(group) = [(group.sum(&:quantity) / 12.0).ceil, 1].max
  end
end
