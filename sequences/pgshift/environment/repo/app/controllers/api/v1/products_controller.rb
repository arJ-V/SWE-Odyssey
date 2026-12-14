module Api
  module V1
    class ProductsController < BaseController
      def index
        scope = Product.active.order(:sku)
        scope = scope.where("title ILIKE ?", "%#{Product.sanitize_sql_like(params[:q])}%") if params[:q].present?
        products, meta = paginate(scope)
        render_data(ProductSerializer.many(products), meta: meta)
      end

      def show
        render_data(ProductSerializer.one(Product.find(params[:id])))
      end
    end
  end
end
