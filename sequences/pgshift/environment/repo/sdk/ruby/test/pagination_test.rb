class PaginationTest < Minitest::Test
  def page(ids, number, per)
    { "data" => ids.map { |i| order_json(id: i) }, "meta" => { "page" => number, "per" => per } }
  end

  def test_each_reads_pages_until_a_short_one
    client = client_with(page([1, 2], 1, 2), page([3, 4], 2, 2), page([5], 3, 2))
    lister = CratelineClient::Lister.new(per: 2) { |n, per| client.orders.list(page: n, per: per) }
    assert_equal [1, 2, 3, 4, 5], lister.map(&:id)
    assert_equal 3, requests.size
  end

  def test_an_exact_multiple_ends_on_an_empty_page
    client = client_with(page([1, 2], 1, 2), page([], 2, 2))
    lister = CratelineClient::Lister.new(per: 2) { |n, per| client.orders.list(page: n, per: per) }
    assert_equal [1, 2], lister.map(&:id)
  end

  def test_pages_are_fetched_only_as_needed
    client = client_with(page((1..200).to_a, 1, 200), page([201], 2, 200))
    assert_equal [1, 2, 3], client.orders.each(status: "draft").first(3).map(&:id)
    assert_equal 1, requests.size
    assert_equal "/api/v1/orders?status=draft&page=1&per=200", requests.first.path
  end

  def test_pages
    client = client_with(page([1, 2], 1, 2), page([3], 2, 2))
    lister = CratelineClient::Lister.new(per: 2) { |n, per| client.orders.list(page: n, per: per) }
    assert_equal [[1, 2], [3]], lister.pages.map { |p| p.map(&:id) }
  end

  def test_page
    p = CratelineClient::Page.new([1, 2], { "page" => 3, "per" => 2 })
    assert_equal 4, p.next_page
    refute p.last?
    assert_nil CratelineClient::Page.new([1], { "page" => 1, "per" => 2 }).next_page
    assert CratelineClient::Page.new([], nil).last?
  end
end
