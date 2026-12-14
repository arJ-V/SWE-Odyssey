require "test_helper"
require_relative "../../support/factories"

# The operator and deploy tasks of lib/tasks/crateline.rake that need no file: development keys, flag
# rows, reprice and balance refresh queues.
class CratelineTasksTest < ActiveSupport::TestCase
  include Factories

  def run_task(name, *args)
    task = Rake::Task[name]
    task.reenable
    out, = capture_io { task.invoke(*args) }
    out
  end

  def queued(job_class) = Job.where(job_class: job_class.name, status: "queued")

  test "seed gives the development keys their tokens again, without new rows" do
    ApiKey.where(label: "alder-dev").update_all(token_digest: "stale")
    assert_no_difference(-> { ApiKey.count }) do
      assert_match(/\Aseed: \d+ development key\(s\)/, run_task("crateline:seed"))
    end
    assert_equal Crateline::ApiAuth.digest("ck_alder_dev"), ApiKey.find_by!(label: "alder-dev").token_digest
  end

  test "seed keeps a key's kind and customer as dev_keys.yml says" do
    key = ApiKey.find_by!(label: "corvid-dev")
    key.update_columns(customer_id: Customer.find_by!(account_code: "ALD-0001").id)
    run_task("crateline:seed")
    assert_equal "COR-0003", key.reload.customer.account_code
    assert_equal "customer", key.kind
  end

  test "flags gives a new customer a row for every declared flag, off" do
    customer = factory_customer
    out = run_task("crateline:flags")
    assert_match(/flags: #{Crateline::Flags.declared.size} declared/, out)
    rows = FeatureFlag.where(customer_id: customer.id).order(:name)
    assert_equal Crateline::Flags.declared.keys.sort, rows.map(&:name)
    assert(rows.none?(&:enabled))
  end

  test "flags leaves a flag that is on, on" do
    customer = factory_customer
    FeatureFlag.create!(customer: customer, name: "pdf_v2", enabled: true)
    run_task("crateline:flags")
    assert Crateline::Flags.enabled?(:pdf_v2, customer)
    assert_not Crateline::Flags.enabled?(:bulk_cancel, customer)
  end

  test "a second flags run adds nothing" do
    factory_customer
    run_task("crateline:flags")
    assert_match(/, 0 row\(s\) added/, run_task("crateline:flags"))
  end

  test "reprice queues a job for each draft order only" do
    customer = factory_customer
    product = factory_product
    drafts = Array.new(2) { factory_order(customer, lines: [[product, 1]]) }
    submitted = factory_order(customer, lines: [[product, 1]], status: "submitted")
    run_task("crateline:reprice")
    ids = queued(RepriceOrderJob).map { |j| j.arguments["order_id"] }
    drafts.each { |o| assert_includes ids, o.id }
    assert_not_includes ids, submitted.id
  end

  test "balances queues one refresh" do
    assert_difference(-> { queued(RefreshBalancesJob).count }, 1) do
      assert_equal "balances: refresh queued\n", run_task("crateline:balances")
    end
  end
end
