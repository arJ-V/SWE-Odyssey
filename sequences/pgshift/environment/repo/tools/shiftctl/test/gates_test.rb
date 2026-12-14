# lint, verify and plan over the fixture repository and over scratch copies of it.
class GatesTest < Minitest::Test
  # The fixture's migrations break four rules, in their down methods too: lint reads every call.
  def test_lint_over_the_fixture
    out, err, code = cli("lint")
    assert_equal 1, code
    assert_equal <<~TEXT, out
      FAIL S6-phase  db/migrate/20250102090000_index_widgets_on_name.rb:11: remove_index in phase :expand
      FAIL S6-phase  db/migrate/20250106090000_bin_tidy.rb:11: data change (update_all) outside phase :backfill
      FAIL S6-phase  db/migrate/20250106090000_bin_tidy.rb:14: remove_check_constraint in phase :expand
      FAIL S7-rewrite  db/migrate/20250103090000_add_label_to_widgets.rb:9: add_column widgets.token with a volatile default (gen_random_uuid())
    TEXT
    assert_match(/lint: 7 rule\(s\), 4 finding\(s\)/, err)
  end

  def test_lint_skips_legacy_migrations
    root = scratch_repo("tools/shiftctl/legacy_migrations.yml" => "versions: []\n")
    out, = cli("lint", root: root)
    assert_match(/FAIL S1-base  db\/migrate\/20240101090000_create_widgets.rb:1: class CreateWidgets inherits ActiveRecord::Migration\[7.1\]/, out)
    assert_match(/FAIL S2-declare  db\/migrate\/20240101090000_create_widgets.rb:1: no shift declared/, out)
  end

  def test_lint_phase_rules
    root = scratch_repo("db/migrate/20250201090000_bad_phases.rb" => <<~RUBY)
      class BadPhases < Shift::SafeMigration
        shift "0201-bad"
        phase :expand

        def up
          remove_column :widgets, :size
          execute "UPDATE widgets SET size = 0"
          add_index :widgets, :size
          rename_column :widgets, :size, :volume
        end
      end
    RUBY
    out, = cli("lint", root: root)
    assert_match(/S3-index  db\/migrate\/20250201090000_bad_phases.rb:8: add_index on existing table widgets without algorithm: :concurrently/, out)
    assert_match(/S5-rename  db\/migrate\/20250201090000_bad_phases.rb:9: rename_column on widgets.size/, out)
    assert_match(/S6-phase  db\/migrate\/20250201090000_bad_phases.rb:6: remove_column in phase :expand/, out)
    assert_match(/S6-phase  db\/migrate\/20250201090000_bad_phases.rb:7: data change \(execute UPDATE\) outside phase :backfill/, out)
  end

  def test_verify_adds_the_registry_rules
    out, err, code = cli("verify")
    assert_equal 1, code
    refute_match(/F1-flags|A1-audited/, out)
    assert_match(/verify: 9 rule\(s\), 4 finding\(s\)/, err)
  end

  def test_verify_finds_an_undeclared_flag_and_a_missing_auditable
    root = scratch_repo("app/models/widget.rb" => "class Widget < ApplicationRecord\n  def x = Crateline::Flags.enabled?(:bin_view, self)\nend\n")
    out, = cli("verify", root: root)
    assert_match(/FAIL F1-flags  app\/models\/widget.rb:2: flag :bin_view is not declared in config\/flags.yml/, out)
    assert_match(/FAIL A1-audited  app\/models\/widget.rb: widgets is audited by: app, but Widget does not include Auditable/, out)
  end

  def test_plan_orders_by_phase
    out, _err, code = cli("plan", "--applied", "20240101090000", "--format", "tsv")
    assert_equal 0, code
    phases = out.lines.map { |l| l.split("\t").first }
    assert_equal phases.sort_by { |p| %w[expand backfill contract].index(p) }, phases
    assert_equal "contract", phases.last
  end

  def test_plan_refuses_a_contract_without_its_expand
    root = scratch_repo("db/migrate/20250301090000_drop_bins_code.rb" => <<~RUBY)
      class DropBinsCode < Shift::SafeMigration
        shift "0301-bin-codes"
        phase :contract

        def up
          remove_column :bins, :code
        end
      end
    RUBY
    out, err, code = cli("plan", "--applied", "20240101090000", root: root)
    assert_equal 1, code, err
    assert_match(/REFUSE plan  db\/migrate\/20250301090000_drop_bins_code.rb: shift 0301-bin-codes has phase :contract but no :expand/, out)
    out, _err, code = cli("plan", "--explain", "--applied", "20240101090000", root: root)
    assert_equal 1, code
    assert_match(/REFUSE plan/, out)
    assert_match(/remove_column bins.code/, out)
  end

  def test_the_real_tree_parses
    ctx = Shiftctl::Context.new(ShiftctlTest::TREE)
    refute_empty ctx.migrations
    ctx.migrations.each { |m| assert_nil m.parse_error, m.rel }
  end
end
