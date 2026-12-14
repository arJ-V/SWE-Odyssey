class ApplicationRecord < ActiveRecord::Base
  primary_abstract_class

  # Two roles (ADR 0004): writes and reads go to the primary unless code asks for the reading role.
  connects_to database: { writing: :primary, reading: :primary_replica }
end
