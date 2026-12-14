require "tmpdir"

module Api
  module V1
    module Staff
      # Warehouse stock (ADR 0009): the stocked products with their bins and figures, a product's
      # movements, deliveries, returns, write-offs and corrections (Warehouse::StockLedger), the
      # replenishment list, and the stock count files (Warehouse::StockFileImport).
      class StockController < BaseController
        # GET /staff/stock?below_reorder=true&aisle=A07
        def index
          bins = StockBin.all.index_by(&:product_id)
          levels = StockLevel.includes(:product).joins(:product).order("products.sku").to_a
          levels.select! { |l| (b = bins[l.product_id]) && l.available <= b.reorder_level } if params[:below_reorder] == "true"
          levels.select! { |l| bins[l.product_id]&.aisle == params[:aisle] } if params[:aisle].present?
          render_data(levels.map { |l| level_json(l, bins[l.product_id]) })
        end

        # GET /staff/stock/:product_id?kind=&from=&to=: the product's figures and its movements, newest first.
        def show
          level = level!
          scope = StockMovement.for_product(level.product_id).latest_first
          scope = scope.where(kind: params[:kind]) if params[:kind].present?
          scope = scope.where(occurred_at: time_param(:from)..) if params[:from].present?
          scope = scope.where(occurred_at: ...time_param(:to)) if params[:to].present?
          movements, meta = paginate(scope)
          render_data(level_json(level, StockBin.find_by(product_id: level.product_id)).merge(movements: movements.map(&:as_staff_json)),
                      meta: meta)
        end

        # POST /staff/stock/:product_id/receipts {"cases", "delivery_note", "note"}
        def receive
          movement = Warehouse::StockLedger.receive!(level!.product_id, cases: int(:cases), delivery_note: params.require(:delivery_note),
                                                                        note: params[:note], by: Crateline::Current.actor)
          render_data(movement.as_staff_json, status: :created)
        end

        # POST /staff/stock/:product_id/returns {"cases", "reference", "note"}
        def returned
          movement = Warehouse::StockLedger.returned!(level!.product_id, cases: int(:cases), reference: params.require(:reference),
                                                                         note: params[:note], by: Crateline::Current.actor)
          render_data(movement.as_staff_json, status: :created)
        end

        # POST /staff/stock/:product_id/write_offs {"cases", "reason"}
        def write_off
          movement = Warehouse::StockLedger.write_off!(level!.product_id, cases: int(:cases), reason: params[:reason],
                                                                          by: Crateline::Current.actor)
          render_data(movement.as_staff_json, status: :created)
        end

        # PUT /staff/stock/:product_id/on_hand {"on_hand", "reason"}: a supervisor's correction.
        def correct
          movement = Warehouse::StockLedger.set_on_hand!(level!.product_id, on_hand: int(:on_hand), reason: params[:reason],
                                                                            by: Crateline::Current.actor)
          render_data(movement&.as_staff_json)
        end

        # PUT /staff/stock/:product_id/bin {"bin", "pick_sequence", "reorder_level", "reorder_cases"}
        def bin
          level = level!
          record = StockBin.find_or_initialize_by(product_id: level.product_id)
          attrs = params.permit(:bin, :pick_sequence, :reorder_level, :reorder_cases).to_h
          attrs["pick_sequence"] ||= record.pick_sequence || ((StockBin.maximum(:pick_sequence) || 0) + 10)
          record.update!(attrs)
          render_data(level_json(level, record))
        end

        # GET /staff/stock/replenishment
        def replenishment
          render_data(Warehouse::Replenishment.call(today: Date.current).map(&:as_json))
        end

        # GET /staff/stock/count_sheet?aisle=A07: the blind count sheet as CSV (Warehouse::CountSheet).
        def count_sheet
          sheet = Warehouse::CountSheet.new(aisle: params[:aisle].presence)
          send_data(sheet.call, type: "text/csv", filename: sheet.filename)
        end

        # GET /staff/stock/files
        def files
          files, meta = paginate(StockFile.latest_first)
          render_data(files.map(&:as_staff_json), meta: meta)
        end

        # GET /staff/stock/files/:id: a count file and the corrections it made.
        def file
          file = StockFile.find(params[:id])
          render_data(file.as_staff_json.merge(corrections: file.stock_movements.order(:product_id).map(&:as_staff_json)))
        end

        # POST /staff/stock/files {"stock_file": {"name", "counted_on", "content", "check"}}: imports a count
        # sent as CSV text (the handheld export). `check: true` reports without applying.
        def import
          attrs = params.require(:stock_file).permit(:name, :counted_on, :content, :check)
          name = File.basename(attrs.require(:name).to_s)
          unless name.match?(/\A[\w.-]+\.csv\z/)
            Crateline::Errors.raise!(:validation_failed, "name must be a .csv file name", fields: { "name" => ["is not a CSV file name"] })
          end
          result = with_upload(name, attrs.require(:content)) do |path|
            Warehouse::StockFileImport.call(path, counted_on: counted_on(attrs[:counted_on]), by: Crateline::Current.actor,
                                                  check: ActiveModel::Type::Boolean.new.cast(attrs[:check]) || false)
          end
          render_data(result.file.as_staff_json.merge(corrections: result.corrections), status: result.file.persisted? ? :created : :ok)
        rescue Warehouse::StockFileImport::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        rescue Imports::CsvFile::Invalid => e
          Crateline::Errors.raise!(:validation_failed, e.message, fields: { "content" => ["is not a stock count"] })
        end

        rescue_from Warehouse::StockLedger::NotStocked do |e|
          render json: { error: { code: "not_found", message: e.message, fields: {} } }, status: :not_found
        end

        rescue_from Warehouse::StockLedger::Refused do |e|
          render json: { error: { code: "validation_failed", message: e.message, fields: {} } }, status: :unprocessable_entity
        end

        private

        def level!
          StockLevel.includes(:product).find_by(product_id: params[:product_id]) or
            raise Warehouse::StockLedger::NotStocked, "product #{params[:product_id]} is not stocked"
        end

        def level_json(level, bin)
          { product_id: level.product_id, sku: level.product.sku, title: level.product.title, unit: level.product.unit,
            on_hand: level.on_hand, reserved: level.reserved, available: level.available, bin: bin&.bin,
            pick_sequence: bin&.pick_sequence, reorder_level: bin&.reorder_level, reorder_cases: bin&.reorder_cases,
            updated_at: level.updated_at }
        end

        def int(name)
          value = params.require(name).to_s
          return value.to_i if value.match?(/\A\d+\z/)

          Crateline::Errors.raise!(:validation_failed, "#{name} must be a whole number of cases", fields: { name.to_s => ["is not a number"] })
        end

        def counted_on(value)
          value.present? ? Date.iso8601(value) : Date.current
        rescue Date::Error
          Crateline::Errors.raise!(:validation_failed, "counted_on must be a date (YYYY-MM-DD)", fields: { "counted_on" => ["is not a date"] })
        end

        # The uploaded text as a file named as the warehouse named it (the import keeps the name).
        def with_upload(name, content)
          Dir.mktmpdir("stock-count") do |dir|
            path = File.join(dir, name)
            File.write(path, content)
            yield path
          end
        end
      end
    end
  end
end
