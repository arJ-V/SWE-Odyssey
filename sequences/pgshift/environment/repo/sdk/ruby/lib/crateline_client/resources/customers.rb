class CratelineClient
  module Resources
    # /customers. A customer key sees and changes only its own customer; a staff key sees every one and
    # creates them.
    class Customers < Base
      # Fields a customer key may change on its own customer; staff may also change STAFF_FIELDS.
      FIELDS = %w[name legal_name email region contact_name contact_phone].freeze
      STAFF_FIELDS = %w[status credit_limit_cents].freeze

      # One page: list(region: "north", status: "active", page: 2)
      def list(region: nil, status: nil, page: 1, per: 50)
        page_of(Customer, path("customers"), compact(region: region, status: status), page: page, per: per)
      end

      # Every customer the key may see, page after page.
      def each(region: nil, status: nil, &block)
        all = lister(Customer, path("customers"), compact(region: region, status: status))
        block ? all.each(&block) : all.each
      end

      # With outstanding_cents.
      def find(id) = one(Customer, connection.get(path("customers", id!(id))))

      # The key's own customer (a customer key): the first and only one its list answers.
      def me
        found = list(per: 1).first
        raise NotFound.new(404, { "error" => { "code" => "not_found", "message" => "the key sees no customer" } }) unless found

        find(found.id)
      end

      # Staff. create(account_code: "ALD-0001", name: "Alder Foods", legal_name: "Alder Foods Ltd", ...)
      def create(**attributes)
        one(Customer, connection.post(path("customers"), { customer: attributes }))
      end

      # update(id, email: "orders@alder.example"); unknown fields raise ArgumentError before sending.
      def update(id, **attributes)
        unknown = attributes.keys.map(&:to_s) - FIELDS - STAFF_FIELDS
        raise ArgumentError, "customers cannot change #{unknown.join(', ')}" if unknown.any?

        one(Customer, connection.patch(path("customers", id!(id)), { customer: attributes }))
      end
    end
  end
end
