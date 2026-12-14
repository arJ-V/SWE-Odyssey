class CratelineClient
  module Resources
    # /products: the active catalogue. Every key sees every product.
    class Products < Base
      def list(q: nil, page: 1, per: 50) = page_of(Product, path("products"), compact(q: q), page: page, per: per)

      def each(q: nil, &block)
        all = lister(Product, path("products"), compact(q: q))
        block ? all.each(&block) : all.each
      end

      def find(id) = one(Product, connection.get(path("products", id!(id))))

      # The product with this SKU, or nil. The API searches titles, not SKUs, so this reads the
      # catalogue; keep the answer if you call it often.
      def by_sku(sku) = each.find { |p| p.sku == sku }

      # {sku => product} for the whole catalogue: one pass, for price lookups.
      def index_by_sku = each.to_h { |p| [p.sku, p] }
    end
  end
end
