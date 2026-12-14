class LocksTest < Minitest::Test
  L = Shiftctl::Explain::Locks

  def test_the_conflict_table_is_symmetric
    L::LEVELS.each do |a|
      L::LEVELS.each do |b|
        assert_equal L.conflict?(a, b), L.conflict?(b, a), "#{a} / #{b}"
      end
    end
  end

  def test_what_each_level_blocks
    assert_equal [], L.blocks(L::AS)
    assert_equal [], L.blocks(L::RE)
    assert_equal [], L.blocks(L::SUE)
    assert_equal ["writes"], L.blocks(L::S)
    assert_equal ["writes"], L.blocks(L::SRE)
    assert_equal ["writes"], L.blocks(L::E)
    assert_equal %w[reads writes], L.blocks(L::AE)
    assert_equal [], L.blocks("NO SUCH LOCK")
  end

  def test_self_conflicts
    refute L.conflict?(L::RE, L::RE), "writers do not block each other at the table level"
    assert L.conflict?(L::SUE, L::SUE), "two concurrent index builds on one table wait for each other"
    refute L.conflict?(L::S, L::S)
  end

  def test_strongest
    assert_equal L::AE, L.strongest([L::S, L::AE, L::RE])
    assert_equal L::SRE, L.strongest([L::SRE, nil, "x"])
    assert_nil L.strongest([])
  end

  def test_lock_text
    lock = Shiftctl::Explain::Lock.new("widgets", L::SUE, nil, false)
    assert_equal "schema changes", lock.blocks_text
    lock.level = nil
    assert_equal "?", lock.blocks_text
  end
end
