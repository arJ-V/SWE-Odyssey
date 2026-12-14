class CratelineClient
  module Resources
    # The staff console (/staff/...): staff keys only; a customer key gets Forbidden.
    class Staff < Base
      # Credit control's view of a customer (ADR 0008 in the main repository).
      def credit(customer_id) = one(Credit, connection.get(path("staff", "customers", id!(customer_id), "credit")))

      # Every declared flag and whether it is on for the customer.
      def flags(customer_id) = Flag.many(connection.get(path("staff", "customers", id!(customer_id), "flags")).data)

      def flag_on?(customer_id, name) = flags(customer_id).any? { |f| f.name == name.to_s && f.enabled? }

      # Turns a flag on or off for one customer; an undeclared flag raises NotFound.
      def set_flag(customer_id, name, enabled)
        url = path("staff", "customers", id!(customer_id), "flags", name.to_s)
        Flag.new(connection.put(url, { enabled: enabled ? true : false }).data)
      end
    end
  end
end
