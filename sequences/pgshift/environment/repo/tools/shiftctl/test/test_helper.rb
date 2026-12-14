require "fileutils"
require "stringio"
require "tmpdir"
require "shiftctl/cli"

module ShiftctlTest
  FIXTURE = File.expand_path("fixtures/repo", __dir__)
  TREE = File.expand_path("../../..", __dir__)

  # A Context whose queries answer from a list of canned results, in order, and remember their SQL.
  class FakeContext < Shiftctl::Context
    attr_reader :queries

    def initialize(root = FIXTURE, results: [])
      super(root)
      @results = results.dup
      @queries = []
    end

    def query(sql, url: nil)
      @queries << sql
      raise Shiftctl::Error, "FakeContext: no result left for #{sql[0, 60]}" if @results.empty?

      @results.shift
    end

    def applied_versions = []
  end

  module Helpers
    def fixture_ctx(results: []) = FakeContext.new(FIXTURE, results: results)

    # A copy of the fixture repository in a temporary directory, with extra files written into it.
    def scratch_repo(files = {})
      dir = Dir.mktmpdir("shiftctl-test")
      FileUtils.cp_r(File.join(FIXTURE, "."), dir)
      files.each do |rel, text|
        path = File.join(dir, rel)
        FileUtils.mkdir_p(File.dirname(path))
        File.write(path, text)
      end
      (@scratch ||= []) << dir
      dir
    end

    def teardown
      Array(@scratch).each { |dir| FileUtils.rm_rf(dir) }
      super
    end

    # $stdout and $stderr of the block, and its value.
    def run_captured
      out = StringIO.new
      err = StringIO.new
      old = [$stdout, $stderr]
      $stdout = out
      $stderr = err
      value = yield
      [out.string, err.string, value]
    ensure
      $stdout, $stderr = old
    end

    def cli(*argv, root: FIXTURE) = run_captured { Shiftctl::CLI.new(argv, root: root).run }

    def migration(ctx, version) = ctx.migrations.find { |m| m.version == version } || flunk("no migration #{version}")
  end
end

Minitest::Test.include(ShiftctlTest::Helpers)
