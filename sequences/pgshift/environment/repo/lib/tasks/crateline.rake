# Rake tasks behind `bin/shiftctl deploy` (seed, flags), `shiftctl dev seed`, and the operators' imports,
# reprice and balance refresh.
require "securerandom"
require "yaml"

module Crateline
  # Rows a database needs besides production's own: the development keys of db/seeds/dev_keys.yml, with
  # their plain tokens (`shiftctl deploy --component seed`). Idempotent: a key whose label exists is
  # given its token again; a key whose customer does not exist is skipped.
  class StagingKeys
    def call
      now = Time.current
      codes = keys.filter_map { |k| k["customer"] }
      customers = Customer.where(account_code: codes).pluck(:account_code, :id).to_h
      rows = keys.filter_map do |k|
        next if k["customer"] && !customers.key?(k["customer"])

        { label: k["label"], kind: k["kind"], customer_id: customers[k["customer"]],
          token_digest: ApiAuth.digest(k["token"]), created_at: now, updated_at: now }
      end
      ApiKey.upsert_all(rows, unique_by: :label, update_only: %i[token_digest kind customer_id]) if rows.any?
      puts "seed: #{rows.size} development key(s)#{", #{keys.size - rows.size} skipped (no such customer)" if rows.size < keys.size}"
    end

    private

    def keys = @keys ||= YAML.load_file(Rails.root.join("db/seeds/dev_keys.yml")).fetch("keys")
  end

  # An empty database's reference data (`shiftctl dev seed`): db/seeds/dev/*.yml. Refuses a database
  # that has customers already.
  class DevSeed
    def call
      abort "dev seed: this database has customers already; it is for an empty database" if Customer.exists?

      now = Time.current
      stamps = { created_at: now, updated_at: now }
      ApplicationRecord.transaction do
        ApplicationRecord.connection.execute("SET LOCAL #{Actor.setting} = 'dev-seed'")
        Customer.insert_all(data("customers").map { |c| c.transform_keys(&:to_sym).merge(stamps) })
        Product.insert_all(data("products").map { |p| p.transform_keys(&:to_sym).merge(active: true, **stamps) })
      end
      StagingKeys.new.call
      puts "dev seed: #{Customer.count} customers, #{Product.count} products"
    end

    private

    def data(name) = YAML.load_file(Rails.root.join("db/seeds/dev/#{name}.yml")).fetch(name)
  end
end

namespace :crateline do
  desc "Give the development keys of db/seeds/dev_keys.yml their tokens (idempotent)"
  task seed: :environment do
    Crateline::StagingKeys.new.call
  end

  desc "Load db/seeds/dev/ into an empty database"
  task dev_seed: :environment do
    Crateline::DevSeed.new.call
  end

  desc "Give every customer a feature_flags row for each flag declared in config/flags.yml (off unless on)"
  task flags: :environment do
    names = Crateline::Flags.declared.keys
    sql = <<~SQL
      INSERT INTO feature_flags (name, customer_id, enabled, created_at, updated_at)
      SELECT f.name, c.id, false, now(), now()
        FROM unnest(ARRAY[#{names.map { |n| ApplicationRecord.connection.quote(n) }.join(', ')}]::text[]) AS f(name)
       CROSS JOIN customers c
      ON CONFLICT (name, customer_id) DO NOTHING
    SQL
    added = ApplicationRecord.connection.exec_update(sql)
    stale = FeatureFlag.where.not(name: names).count
    puts "flags: #{names.size} declared, #{added} row(s) added#{", #{stale} row(s) of undeclared flags" if stale.positive?}"
  end

  desc "Import customers from a CSV file (account_code,name,legal_name,email,region); existing codes are updated"
  task :import, [:path] => :environment do |_t, args|
    abort "usage: bin/rails 'crateline:import[path/to/customers.csv]'" unless args[:path]
    Crateline::Actor.tag!("import:#{File.basename(args[:path])}")
    counts = Hash.new(0)
    Imports::CsvFile.new(args[:path], required: %w[account_code name legal_name email region]).rows.each do |row|
      customer = Customer.find_or_initialize_by(account_code: row.fetch("account_code"))
      customer.assign_attributes(name: row.fetch("name"), legal_name: row.fetch("legal_name"),
                                 email: row.fetch("email"), region: row.fetch("region"))
      counts[customer.new_record? ? :created : :updated] += 1 if customer.changed?
      customer.save!
    end
    puts "import: #{counts[:created]} created, #{counts[:updated]} updated"
  ensure
    Crateline::Actor.reset! if args && args[:path]
  end

  desc "Queue a RepriceOrderJob for every draft order (after a price list change)"
  task reprice: :environment do
    ids = Order.where(status: "draft").pluck(:id)
    ids.each { |id| RepriceOrderJob.enqueue(order_id: id) }
    puts "reprice: #{ids.size} job(s) queued"
  end

  desc "Import the bank's payments file (CSV: received_on,bank_reference,account_code,invoice_number,amount)"
  task :payments, [:path] => :environment do |_t, args|
    abort "usage: bin/rails 'crateline:payments[path/to/payments.csv]'" unless args[:path]
    Crateline::Actor.tag!("import:#{File.basename(args[:path])}")
    result = Credit::PaymentImport.call(args[:path])
    puts "payments: #{result.read} read, #{result.added} added, #{result.unmatched} unmatched, #{result.paid} invoice(s) paid"
  ensure
    Crateline::Actor.reset! if args && args[:path]
  end

  desc "Queue a RefreshBalancesJob (credit control's balance cache)"
  task balances: :environment do
    RefreshBalancesJob.enqueue
    puts "balances: refresh queued"
  end
end
