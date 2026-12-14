# Steps through a method of the migration, in a loop and behind a condition, and a write outside steps.
class BinTidy < Shift::SafeMigration
  shift "0105-bin-tidy"
  phase :expand

  COLUMNS = %i[aisle shelf].freeze

  def up
    COLUMNS.each { |column| add_column :bins, column, :string }
    add_capacity if ENV["WITH_CAPACITY"]
    Bin.where(aisle: nil).update_all(aisle: "A")
    reversible do |dir|
      dir.up { add_check_constraint :bins, "char_length(code) > 0", name: "bins_code_present", validate: false }
      dir.down { remove_check_constraint :bins, name: "bins_code_present" }
    end
  end

  private

  def add_capacity
    add_column :bins, :capacity, :integer
  end
end
