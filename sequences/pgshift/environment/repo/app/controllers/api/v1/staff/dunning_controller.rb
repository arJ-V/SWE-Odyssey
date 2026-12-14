module Api
  module V1
    module Staff
      # Dunning letters and the aged-debt view (ADR 0008).
      class DunningController < BaseController
        # GET /staff/dunning?customer_id=&stage=&since=
        def index
          scope = DunningLetter.includes(:customer).order(sent_on: :desc, id: :desc)
          scope = scope.for_customer(params[:customer_id]) if params[:customer_id].present?
          scope = scope.where(stage: params[:stage]) if params[:stage].present?
          scope = scope.sent_since(date_param(:since)) if params[:since].present?
          letters, meta = paginate(scope)
          render_data(letters.map(&:as_staff_json), meta: meta)
        end

        def show
          letter = DunningLetter.find(params[:id])
          render_data(letter.as_staff_json.merge(text: Credit::LetterText.lines(letter)))
        end

        # GET /staff/dunning/:id/pdf: the letter as it prints today.
        def pdf
          letter = DunningLetter.find(params[:id])
          send_data Credit::LetterPrinting.new(nil).render(letter), type: "application/pdf", filename: letter.file_name
        end

        # GET /staff/dunning/preview?on=YYYY-MM-DD: what a run on that day would send (default today).
        def preview
          plan = Credit::Dunning.new(today: date_param(:on) || Date.current).plan
          render_data(plan.map(&:as_json), meta: { letters: plan.size, by_stage: plan.group_by(&:stage).transform_values(&:size) })
        end

        # GET /staff/aged_debt?region=&min_overdue_cents=: customers with an open balance, worst first.
        def aged_debt
          view = Credit::AgedDebt.new(region: params[:region], min_overdue_cents: params.fetch(:min_overdue_cents, 0))
          page = [params.fetch(:page, 1).to_i, 1].max
          per = params.fetch(:per, PER_DEFAULT).to_i.clamp(1, PER_MAX)
          render_data(view.page(page: page, per: per).map(&:as_json), meta: { page: page, per: per, **view.totals })
        end

        # GET /staff/dunning/statement/:customer_id (?format=pdf for the PDF): the live statement of account.
        def statement
          statement = Credit::AccountStatement.new(customer)
          if params[:format] == "pdf"
            send_data statement.pdf, type: "application/pdf", filename: "#{customer.account_code}-statement-#{Date.current.iso8601}.pdf"
          else
            render_data(statement.as_json)
          end
        end

        private

        def date_param(name)
          Date.iso8601(params[name]) if params[name].present?
        rescue Date::Error
          Crateline::Errors.raise!(:bad_request, "#{name} must be a date (YYYY-MM-DD)", fields: { name.to_s => ["is not a date"] })
        end
      end
    end
  end
end
