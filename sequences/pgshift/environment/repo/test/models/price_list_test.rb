require "test_helper"

class PriceListTest < ActiveSupport::TestCase
  def list(**attrs)
    PriceList.new({ reference: "PL-2031-01", effective_on: Date.new(2031, 1, 6), source_file: "prices.csv",
                    source_digest: SecureRandom.hex(32), uploaded_by: "import:prices.csv" }.merge(attrs))
  end

  test "references are PL-<year>-<month>, with a suffix for a second list" do
    assert list.valid?
    assert list(reference: "PL-2031-01-B").valid?
    assert_not list(reference: "2031-01").valid?
    assert_equal "PL-2031-01", PriceList.reference_for(Date.new(2031, 1, 6))
  end

  test "an applied list never changes" do
    l = list
    l.save!
    l.update!(status: "applied", applied_at: Time.current, applied_by: "import:prices.csv")
    l.effective_on = Date.new(2031, 2, 1)
    assert_not l.valid?
    assert_includes l.errors[:effective_on], "cannot change on an applied price list"
  end

  test "an item for a new product needs a title and a unit" do
    item = PriceListItem.new(price_list: list, sku: "SKU-99999", price_cents: 1000)
    assert_not item.valid?
    assert item.errors[:title].any?
    product = Product.first
    item = PriceListItem.new(price_list: list, sku: product.sku, product: product, price_cents: product.price_cents * 2,
                             previous_cents: product.price_cents)
    assert item.valid?, item.errors.full_messages.to_sentence
    assert_equal 100.0, item.change_percent
  end

  test "due lists are drafts whose date has come" do
    due = list(effective_on: Date.current).tap(&:save!)
    list(reference: "PL-2031-02", effective_on: Date.current + 30).save!
    assert_includes PriceList.due, due
    assert_equal [due.id], PriceList.due.where(reference: %w[PL-2031-01 PL-2031-02]).pluck(:id)
  end
end
