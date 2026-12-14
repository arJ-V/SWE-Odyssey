module Reports
  # How the warehouse picked, by day and region: waves, orders and cases, the minutes from release to
  # picked and from picked to dispatch (median and slowest), and short lines (fewer cases picked than
  # ordered) with their reasons. Cancelled waves are counted apart; waves not yet picked are left out
  # of the timings.
  class PickPerformance < Report
    def initialize(from:, to:, region: nil)
      super()
      check_range!(from, to)
      check_region!(region)
      @from = from
      @to = to
      @region = region
    end

    private

    def params = { from: @from.iso8601, to: @to.iso8601, region: @region }

    def figures
      waves = scope.where.not(status: "cancelled").to_a
      shorts = WaveLine.joins(:pick_wave).merge(scope).where("wave_lines.picked_quantity < wave_lines.quantity")
                       .group("pick_waves.pick_on", "pick_waves.region", "wave_lines.short_reason")
                       .pluck("pick_waves.pick_on", "pick_waves.region", "wave_lines.short_reason", Arel.sql("count(*)"),
                              Arel.sql("sum(wave_lines.quantity - wave_lines.picked_quantity)"))
      cancelled = scope.where(status: "cancelled").group(:pick_on, :region).count
      days = waves.group_by { |w| [w.pick_on, w.region] }.sort.map do |(day, region), group|
        day_shorts = shorts.select { |d, r, *| d == day && r == region }
        { pick_on: day.iso8601, region: region, waves: group.size, cancelled: cancelled.fetch([day, region], 0),
          orders: group.sum(&:orders_count), lines: group.sum(&:lines_count), cases: group.sum(&:cases_count),
          pick_minutes: stats(group.filter_map { |w| minutes(w.released_at, w.picked_at) }),
          dispatch_minutes: stats(group.filter_map { |w| minutes(w.picked_at, w.dispatched_at) }),
          short_lines: day_shorts.sum { _1[3] }, short_cases: day_shorts.sum { _1[4].to_i },
          short_reasons: day_shorts.to_h { |_, _, reason, n, _| [reason || "unknown", n] } }
      end
      lines = days.sum { _1[:lines] }
      short = days.sum { _1[:short_lines] }
      { days: days,
        totals: { waves: days.sum { _1[:waves] }, cancelled: cancelled.values.sum, orders: days.sum { _1[:orders] },
                  lines: lines, cases: days.sum { _1[:cases] }, short_lines: short,
                  short_rate_pct: lines.zero? ? 0.0 : ((short * 100.0) / lines).round(2),
                  pick_minutes: stats(waves.filter_map { |w| minutes(w.released_at, w.picked_at) }) } }
    end

    def table
      [%w[pick_on region waves cancelled orders lines cases pick_median_min pick_max_min dispatch_median_min short_lines short_cases],
       @data[:days].map do |d|
         [d[:pick_on], d[:region], d[:waves], d[:cancelled], d[:orders], d[:lines], d[:cases], d[:pick_minutes][:median],
          d[:pick_minutes][:max], d[:dispatch_minutes][:median], d[:short_lines], d[:short_cases]]
       end]
    end

    def scope
      waves = PickWave.where(pick_on: @from..@to)
      @region ? waves.where(region: @region) : waves
    end

    def minutes(from, to) = from && to ? ((to - from) / 60.0).round : nil

    def stats(values)
      return { median: nil, max: nil } if values.empty?

      sorted = values.sort
      mid = sorted.size / 2
      median = sorted.size.odd? ? sorted[mid] : ((sorted[mid - 1] + sorted[mid]) / 2.0).round
      { median: median, max: sorted.last }
    end
  end
end
