class CliTest < Minitest::Test
  def test_help_lists_every_command
    out, _err, code = cli("--help")
    assert_equal 0, code
    %w[deploy up status lint verify plan release rehearse schema-cache dev test load locks hold lag pool audit export].each do |command|
      assert_match(/^  #{Regexp.escape(command)}\b/, out, "help does not list #{command}")
    end
    assert_match(/plan --explain/, out)
  end

  def test_unknown_command
    _out, err, code = cli("frobnicate")
    assert_equal 2, code
    assert_match(/unknown command frobnicate/, err)
  end

  def test_root_option
    out, _err, code = cli("plan", "--explain", "--all", "--root", ShiftctlTest::FIXTURE, root: "/nonexistent")
    assert_equal 0, code
    assert_match(/0101-bins/, out)
  end

  def test_args
    args = ["--limit", "5", "--format=tsv", "--wide", "rest"]
    assert_equal "5", Shiftctl::Args.take(args, "--limit")
    assert_equal "tsv", Shiftctl::Args.take(args, "--format")
    assert_equal "x", Shiftctl::Args.take(args, "--missing", "x")
    assert Shiftctl::Args.flag(args, "--wide")
    refute Shiftctl::Args.flag(args, "--wide")
    assert_equal ["rest"], args
    assert_raises(Shiftctl::Error) { Shiftctl::Args.take(["--limit"], "--limit") }
  end

  def test_context_databases
    ctx = Shiftctl::Context.new(ShiftctlTest::FIXTURE, databases: { "crateline" => "crateline_copy" })
    assert_equal "postgres://pgbouncer:6432/crateline_copy", ctx.primary_url
    assert_equal "not a url", ctx.database_url("not a url")
    assert_equal "postgres://db:5432/other", Shiftctl::Context.on_database("postgres://db:5432/crateline", "other")
  end

  def test_dev_keys
    out, _err, code = cli("dev", "keys")
    assert_equal 0, code
    assert_match(/^  floor-dev\s+staff\s+\(all\)\s+sk_floor_dev$/, out)
    assert_match(/^  depot-dev\s+customer\s+DEP-0001\s+ck_depot_dev$/, out)
    assert_match(%r{Bearer sk_floor_dev' http://127.0.0.1:3000/api/v1/customers}, out)
  end

  def test_dev_needs_a_subcommand
    _out, err, code = cli("dev", "reseed")
    assert_equal 2, code
    assert_match(/dev: seed \| keys \| drop-test/, err)
  end

  def test_dev_direct_url_skips_the_pool
    ctx = Shiftctl::Context.new(ShiftctlTest::FIXTURE)
    assert_equal "postgres://db:5432/crateline_test", Shiftctl::Dev.direct_url(ctx, "crateline_test")
  end
end
