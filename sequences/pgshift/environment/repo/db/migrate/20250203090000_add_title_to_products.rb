# Products: `name` becomes `title` (the catalogue's word for it). Expand: the new column, kept equal to
# the old one while both exist.
class AddTitleToProducts < Shift::SafeMigration
  shift "0012-product-title"
  phase :expand

  def change
    add_column :products, :title, :string
    sync_columns :products, from: :name, to: :title
  end
end
