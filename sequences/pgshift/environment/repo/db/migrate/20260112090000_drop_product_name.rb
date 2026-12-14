# Contract of 0012-product-title: nothing reads products.name any more.
class DropProductName < Shift::SafeMigration
  shift "0012-product-title"
  phase :contract

  def up
    drop_sync :products, from: :name, to: :title
    change_column_null :products, :title, false
    remove_column :products, :name
  end
end
