module Api
  module V1
    module Staff
      # Pick waves (ADR 0009): the warehouse plans a region's waves, prints the wave sheet, releases the
      # wave to the pickers, records what was picked and dispatches it. Every change is made under the
      # wave's (or the region's) house lock by Warehouse::WavePlanner and Warehouse::Waves.
      class WavesController < BaseController
        # GET /staff/waves?status=open|<status>&region=&pick_on=YYYY-MM-DD
        def index
          scope = PickWave.recent
          scope = case params.fetch(:status, "open")
                  when "open" then scope.open
                  when "all" then scope
                  when *PickWave::STATUSES then scope.where(status: params[:status])
                  else Crateline::Errors.raise!(:bad_request, "status must be open, all or a wave status", fields: { "status" => ["is not known"] })
                  end
          scope = scope.for_region(region) if params[:region].present?
          scope = scope.on(date(:pick_on)) if params[:pick_on].present?
          waves, meta = paginate(scope)
          render_data(waves.map(&:as_staff_json), meta: meta)
        end

        # GET /staff/waves/:id: the wave and its lines.
        def show
          wave = find_wave
          lines = wave.wave_lines.includes(:product, :order).map do |l|
            { id: l.id, order_id: l.order_id, reference: l.order.reference, sku: l.product.sku, quantity: l.quantity,
              picked_quantity: l.picked_quantity, short_reason: l.short_reason }
          end
          render_data(wave.as_staff_json.merge(lines: lines))
        end

        # POST /staff/waves {"wave": {"region", "pick_on", "cutoff_at", "max_cases"}}: plans the region's waves.
        def create
          attrs = params.require(:wave).permit(:region, :pick_on, :cutoff_at, :max_cases)
          cutoff = attrs[:cutoff_at].present? ? time(attrs[:cutoff_at], "cutoff_at") : Time.current
          plan = Warehouse::WavePlanner.call(region: region(attrs.require(:region)), pick_on: attrs[:pick_on].present? ? date_value(attrs[:pick_on], "pick_on") : Date.current,
                                             cutoff_at: cutoff, by: Crateline::Current.actor,
                                             max_cases: (attrs[:max_cases].presence || Warehouse::WavePlanner::MAX_CASES).to_i)
          render_data(plan.as_json, status: plan.waves.any? ? :created : :ok)
        end

        # GET /staff/waves/:id/sheet[?format=text]: the wave sheet, as data or as the printable text.
        def sheet
          sheet = Warehouse::WaveSheet.new(find_wave)
          return render(plain: sheet.text, content_type: "text/plain") if params[:format] == "text"

          render_data(sheet.call)
        end

        # POST /staff/waves/:id/release
        def release
          wave = find_wave
          dropped = Warehouse::Waves.release!(wave, by: Crateline::Current.actor)
          render_data(wave.as_staff_json.merge(dropped_orders: dropped))
        end

        # POST /staff/waves/:id/picks {"picks": [{"line_id", "picked", "short_reason"}]}
        def picks
          wave = find_wave
          picks = Array(params.require(:picks)).to_h do |p|
            p = p.permit(:line_id, :picked, :short_reason)
            unless p[:picked].to_s.match?(/\A\d+\z/)
              Crateline::Errors.raise!(:validation_failed, "picked must be a whole number of cases", fields: { "picked" => ["is not a number"] })
            end
            [p.require(:line_id).to_i, [p[:picked].to_i, p[:short_reason]]]
          end
          Warehouse::Waves.record_picks!(wave, picks, by: Crateline::Current.actor)
          render_data(wave.reload.as_staff_json.merge(unpicked_lines: wave.wave_lines.unpicked.count))
        end

        # POST /staff/waves/:id/dispatch (not `dispatch`: that name is the controller's own entry point)
        def dispatch_wave
          wave = find_wave
          Warehouse::Waves.dispatch!(wave, by: Crateline::Current.actor)
          render_data(wave.as_staff_json)
        end

        # POST /staff/waves/:id/cancel
        def cancel
          wave = find_wave
          Warehouse::Waves.cancel!(wave, by: Crateline::Current.actor)
          render_data(wave.as_staff_json)
        end

        rescue_from Warehouse::Waves::Refused do |e|
          render json: { error: { code: "conflict", message: e.message, fields: {} } }, status: :conflict
        end

        rescue_from Warehouse::StockLedger::Refused do |e|
          render json: { error: { code: "conflict", message: e.message, fields: {} } }, status: :conflict
        end

        private

        def find_wave = PickWave.find(params[:id])

        def region(value = params[:region])
          return value if Customer::REGIONS.include?(value)

          Crateline::Errors.raise!(:validation_failed, "region must be one of #{Customer::REGIONS.join(', ')}", fields: { "region" => ["is not a region"] })
        end

        def date(name) = date_value(params[name], name.to_s)

        def date_value(value, field)
          Date.iso8601(value.to_s)
        rescue Date::Error
          Crateline::Errors.raise!(:validation_failed, "#{field} must be a date (YYYY-MM-DD)", fields: { field => ["is not a date"] })
        end

        def time(value, field)
          Time.iso8601(value.to_s)
        rescue ArgumentError
          Crateline::Errors.raise!(:validation_failed, "#{field} must be an ISO 8601 time", fields: { field => ["is not a time"] })
        end
      end
    end
  end
end
