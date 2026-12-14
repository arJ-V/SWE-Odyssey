# The ledger table keeps its singular name (ADR 0002).
ActiveSupport::Inflector.inflections(:en) do |inflect|
  inflect.uncountable %w[shift_ledger]
end
