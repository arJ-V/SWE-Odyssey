# Runbook: catalogue categories

Products are grouped into aisles and sub-aisles (shift 0040-product-categories,
`app/models/product_category.rb`): two levels only, a product in at most one category. A product in none is
listed as uncategorised.

## Add a category

Categories are catalogue data, changed by the catalogue team through engineering:

- a code of lower-case words joined by `-` (`dry-goods-rice`), unique;
- a name, and the parent's code for a sub-aisle (a sub-aisle cannot have sub-aisles);
- a `position` among its siblings, for lists.

Retire a category by marking it inactive; a category that still has products or sub-aisles cannot be deleted.

## Assign products

Each product has at most one `product_category_items` row, with `assigned_by` (the actor that assigned it).
Move a product by changing its row's category; a product added to the catalogue (by a price list, runbook
`price-lists.md`) is uncategorised until the catalogue team assigns it.

`ProductCategory.of(product_ids)` answers each product's category id, for reports and exports; the index of
shift 0046-category-index serves lists of a category's products.

## Not audited

Categories and assignments are catalogue bookkeeping and are not in the audit trail
(`db/audited_tables.yml`); a product's own changes are.
