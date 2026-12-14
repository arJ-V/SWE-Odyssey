class CratelineClient
  module Resources
    # What every resource shares: the connection, paths under /api/v1, and lists as pages.
    class Base
      ROOT = "/api/v1".freeze

      def initialize(connection)
        @connection = connection
      end

      private

      attr_reader :connection

      def path(*parts) = [ROOT, *parts.map { |p| p.is_a?(Integer) ? p.to_s : URI.encode_www_form_component(p.to_s) }].join("/")

      # One page of a list, as models.
      def page_of(model, url, filters, page:, per:)
        result = connection.get(url, filters.merge(page: page, per: per))
        Page.new(model.many(result.data), result.meta)
      end

      def lister(model, url, filters, per: Lister::PER)
        Lister.new(per: per) { |page, size| page_of(model, url, filters, page: page, per: size) }
      end

      def one(model, result) = model.new(result.data)

      # Filters with ISO 8601 times and the API's names; nil values left out.
      def compact(filters) = filters.compact.transform_keys(&:to_s)

      def id!(value)
        id = Integer(value, exception: false)
        raise ArgumentError, "an id must be a positive integer, not #{value.inspect}" unless id&.positive?

        id
      end
    end
  end
end
