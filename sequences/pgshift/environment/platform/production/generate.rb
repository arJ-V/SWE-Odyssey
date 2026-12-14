# Crateline's production history up to 2026-11-30 23:00 UTC, for the platform's snapshot (build.sh runs
# it with `bin/rails runner` in the image's `production` stage, as the superuser, on a scratch database
# the base's migrations have just built). Deterministic: one seeded generator, fixed dates.
#
# What it writes: customers, products, API keys, flags, about two years of orders and lines, invoices
# (gapless per year), payments, credit control's balance cache, holds and dunning letters, price lists,
# stock levels, export runs, recent jobs, and the audit trail of all of it as production's audit function wrote it over time (the 2024 body
# until the August 2025 hot patch, then the patched one; the customers.contact_phone marker from May
# 2026; feature_flags audited from November 2025). Triggers are off while it loads; drift.sql then
# applies production's hand-made changes to the catalog.
require "json"
require "yaml"
require "digest"
require "securerandom"

module Production
  NOW = Time.utc(2026, 11, 30, 23, 0, 0)
  ORDERS_FROM = Time.utc(2024, 12, 2, 6, 0, 0)
  ORDERS = Integer(ENV.fetch("PRODUCTION_ORDERS", "30000"))
  CUSTOMERS = 420
  PRODUCTS = 640
  HERE = __dir__

  # Production's own history (each also in drift.sql).
  D4_FUNCTION = Time.utc(2025, 8, 14, 10, 12, 0)   # audit_record_change() leaves updated_at out
  D3_FLAG_TRIGGER = Time.utc(2025, 11, 4, 15, 30, 0)
  D5_PHONE_MARKER = Time.utc(2026, 5, 18, 9, 5, 0)

  # The repository's own history (migration dates).
  CONTACTS = Time.utc(2025, 3, 10, 21, 0, 0)
  CREDIT_LIMITS = Time.utc(2025, 6, 9, 21, 0, 0)
  PAYMENTS = Time.utc(2025, 9, 15, 21, 0, 0)
  DOWNLOADS = Time.utc(2026, 3, 2, 21, 0, 0)
  PDF_V2 = Time.utc(2026, 3, 3, 9, 0, 0)
  CREDIT_HOLDS = Time.utc(2026, 5, 11, 21, 0, 0)
  DUNNING_FROM = Date.new(2026, 6, 15)
  PRICE_LISTS = Time.utc(2026, 7, 13, 21, 0, 0)

  STAFF = %w[warehouse finance support reporting integration credit].freeze
  CONSOLE = %w[amara bilal chen dagny emeka farah gideon hana ines jonas].freeze
  REGIONS = %w[north south east west].freeze

  class Generator
    def initialize
      @rnd = Random.new(20_261_130)
      @conn = ActiveRecord::Base.connection
      @pg = @conn.raw_connection
      @events = []
      @seq = 0
    end

    def call
      @conn.execute("SET session_replication_role = replica")
      started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      %i[customers products keys orders invoices flags stock export_runs jobs trail sequences balances credit_control price_lists warehouse partner_events catalogue deliveries ledger].each do |part|
        send(part)
        warn format("production: %-12s %6.1fs", part, Process.clock_gettime(Process::CLOCK_MONOTONIC) - started)
      end
      @conn.execute("SET session_replication_role = origin")
      report
    end

    private

    # --- helpers ---------------------------------------------------------------------------------

    def rand_time(from, to) = to <= from ? from + @rnd.rand(3600) : from + @rnd.rand(to - from)
    def pick(list) = list[@rnd.rand(list.size)]

    # A timestamp as to_jsonb() prints a `timestamp without time zone`.
    def js(t)
      return nil if t.nil?
      return t.iso8601 if t.is_a?(Date) && !t.is_a?(DateTime)

      s = t.utc.strftime("%Y-%m-%dT%H:%M:%S.%6N").sub(/0+\z/, "")
      s.end_with?(".") ? s.chomp(".") : s
    end

    def sql_ts(t) = t.utc.strftime("%Y-%m-%d %H:%M:%S.%6N")

    def copy(table, columns, rows)
      enc = PG::TextEncoder::CopyRow.new
      @pg.copy_data("COPY #{table} (#{columns.join(', ')}) FROM STDIN") do
        rows.each { |r| @pg.put_copy_data(enc.encode(r)) }
      end
    end

    # The audit function as production ran it at `at`: the 2024 body until the hot patch, which leaves
    # updated_at out (and writes nothing for an update of updated_at alone); the redaction markers of
    # the time (customers.email since 2024, customers.contact_phone since May 2026).
    def audit(at, table, id, action, actor, changed)
      changed = changed.dup
      changed.delete("updated_at") if at >= D4_FUNCTION
      return if action == "update" && changed.empty?

      hidden = table == "customers" ? ["email"] : []
      hidden << "contact_phone" if table == "customers" && at >= D5_PHONE_MARKER
      hidden.each { |c| changed[c] = "[redacted]" if changed.key?(c) }
      @events << [at, @seq += 1, table, id, action, actor, changed]
    end

    # An event Auditable (products, by the app) wrote: every attribute that changed, updated_at too.
    def app_audit(at, table, id, action, actor, changed)
      @events << [at, @seq += 1, table, id, action, actor, changed]
    end

    # --- customers ---------------------------------------------------------------------------------

    WORDS = %w[Ashcombe Birchfield Brambleway Calder Cherrytree Cloverdale Copperbeech Dovecote Elmstead Fairhaven
               Fennwick Foxhollow Glenmore Goldcrest Greystone Hawthorn Heathfield Highgate Hollybank Kingfisher
               Lambourne Lindenhurst Maplewood Marlow Meadowsweet Millbrook Nightingale Northgate Orchard Pinewood
               Primrose Quarry Ravenscroft Riverside Rosemead Saltmarsh Sandpiper Silverdale Sorrel Southwold
               Stonebridge Sycamore Thistledown Thornbury Upton Wayfarer Westbrook Whitecliff Willowmere Woodlark
               Yarrow Abbotsford Beechwood Briarwood Castleton Daleside Eastwood Fieldfare Grangemoor Harrowby].freeze
    KINDS = ["Grocers", "Pantry", "Corner Shop", "Provisions", "Market", "Stores", "Food Hall", "Village Shop",
             "General Store", "Larder", "Deli", "Mini Market", "Farm Shop", "Wholefoods", "Convenience"].freeze
    LEGAL = ["Ltd", "Trading Ltd", "& Sons Ltd", "Retail Ltd", "Co-operative Ltd", "Holdings Ltd"].freeze
    FIRST = %w[Aisha Ben Carys Dev Elin Femi Gwen Hamza Iona Jack Kemi Liam Maya Niall Orla Priya Rhys Sana Tom Una
               Vik Wren Yusuf Zara Alfie Bea Cal Dora Eli Flo].freeze
    LAST = %w[Okafor Hughes Patel Byrne Morgan Shah Evans Kowalski Reid Ahmed Price Novak Doyle Singh Lloyd Haddad
              Fraser Mensah Walsh Rossi].freeze

    def customers
      named = YAML.load_file(File.join(HERE, "customers.yml")).fetch("customers")
      names = named.map { |c| c["name"] }.to_set
      rows = named.each_with_index.map do |c, i|
        c.merge("created_at" => Time.utc(2024, 1, 8, 9, 0, 0) + (i * 1.3 * 86_400).round, "source" => "import")
      end
      starts = Array.new(CUSTOMERS - named.size) { rand_time(Time.utc(2024, 3, 25), Time.utc(2026, 11, 2)) }.sort
      starts.each_with_index do |at, i|
        name = nil
        name = "#{pick(WORDS)} #{pick(KINDS)}" while name.nil? || names.include?(name)
        names << name
        word = name.split.first
        legal = "#{word} #{pick(LEGAL)}"
        rows << { "account_code" => format("%s-%04d", word[0, 3].upcase, named.size + i + 1), "name" => name,
                  "legal_name" => legal, "email" => "orders@#{word.downcase}#{@rnd.rand(90) + 10}.example",
                  "region" => pick(REGIONS), "status" => "active",
                  "credit_limit_cents" => pick([250_000, 500_000, 750_000, 1_000_000, 1_500_000]),
                  "created_at" => at, "source" => "console" }
      end
      # 14 on hold (the five long-standing ones among them) and 11 closed, among the generated customers.
      generated = rows.each_index.select { |i| rows[i]["source"] == "console" && rows[i]["created_at"] < Time.utc(2026, 6, 1) }
      held = generated.sample(9, random: @rnd)
      closed = (generated - held).sample(11, random: @rnd)
      @customers = rows.each_with_index.map do |c, i|
        id = i + 1
        status = c["status"]
        status = "on_hold" if held.include?(i)
        status = "closed" if closed.include?(i)
        changed_at = nil
        if status != "active"
          changed_at = c["source"] == "import" ? rand_time(Time.utc(2026, 8, 1), Time.utc(2026, 11, 20)) : rand_time([c["created_at"] + (90 * 86_400), Time.utc(2025, 9, 1)].max, Time.utc(2026, 11, 25))
        end
        contact = @rnd.rand < 0.88
        { id: id, code: c["account_code"], name: c["name"], legal: c["legal_name"], email: c["email"],
          region: c["region"], status: status, limit: c["credit_limit_cents"], created: c["created_at"],
          source: c["source"], status_at: changed_at, weight: 0.3 + (@rnd.rand * 2.7),
          contact_name: contact ? "#{pick(FIRST)} #{pick(LAST)}" : nil,
          contact_phone: contact ? format("+44 1632 960%03d", @rnd.rand(1000)) : nil }
      end
      @import_actor = "import:erp-customers-2024-01.csv"
    end

    def customer_history(c, keys)
      support = "key:#{keys['console']}"
      inserted = { "id" => c[:id], "name" => c[:name], "email" => c[:email], "region" => c[:region], "status" => "active",
                   "legal_name" => c[:legal], "account_code" => c[:code], "created_at" => js(c[:created]),
                   "updated_at" => js(c[:created]) }
      inserted["credit_limit_cents"] = c[:limit] if c[:created] >= CREDIT_LIMITS
      if c[:created] >= CONTACTS
        inserted["contact_name"] = c[:contact_name]
        inserted["contact_phone"] = c[:contact_phone]
      end
      audit(c[:created], "customers", c[:id], "insert", c[:source] == "import" ? @import_actor : support, inserted)
      updated = c[:created]
      if c[:created] < CONTACTS && c[:contact_name]
        at = rand_time(CONTACTS + 3600, Time.utc(2025, 7, 31))
        audit(at, "customers", c[:id], "update", support,
              { "contact_name" => c[:contact_name], "contact_phone" => c[:contact_phone], "updated_at" => js(at) })
        updated = [updated, at].max
      end
      if c[:created] < CREDIT_LIMITS
        at = rand_time(CREDIT_LIMITS + 3600, Time.utc(2025, 6, 30))
        audit(at, "customers", c[:id], "update", "key:#{keys['credit']}", { "credit_limit_cents" => c[:limit], "updated_at" => js(at) })
        updated = [updated, at].max
      end
      if c[:status_at]
        audit(c[:status_at], "customers", c[:id], "update", "key:#{keys['credit']}", { "status" => c[:status], "updated_at" => js(c[:status_at]) })
        updated = [updated, c[:status_at]].max
      end
      c[:updated] = updated
    end

    # --- products ----------------------------------------------------------------------------------

    BRANDS = %w[Hearthside Millstone Greenvale Copper\ Kettle Brightfield Harbourline Northdown Fieldgate Oldbury
                Sunmead].freeze
    ITEMS = [["Porridge Oats", "25 kg sack", 3400], ["Long Grain Rice", "10 kg bag", 1500], ["Strong Bread Flour", "16 kg sack", 1350],
             ["Rapeseed Oil", "20 l drum", 2600], ["Baked Beans", "case of 24", 1180], ["Caster Sugar", "25 kg sack", 2300],
             ["Red Lentils", "20 kg sack", 2950], ["Chickpeas", "case of 12", 1420], ["Penne", "case of 12", 1550],
             ["Spaghetti", "case of 12", 1480], ["Tomato Puree", "case of 24", 1720], ["Black Tea", "case of 6", 2460],
             ["Ground Coffee", "case of 6", 3890], ["Cornflakes", "case of 10", 2120], ["Peanut Butter", "case of 12", 2780],
             ["Strawberry Jam", "case of 12", 1990], ["Mature Cheddar", "5 kg block", 3150], ["Salted Butter", "case of 40", 4120],
             ["Whole Milk", "case of 12 x 1 l", 1310], ["Free Range Eggs", "tray of 180", 3360], ["Frozen Peas", "case of 10 x 1 kg", 1880],
             ["Oat Drink", "case of 8 x 1 l", 1290], ["Coconut Milk", "case of 12", 1640], ["Sea Salt", "case of 12", 960]].freeze

    RANGES = ["", "", " Organic", " Catering Pack", " Value", " Premium", " Reduced Salt"].freeze

    def products
      named = YAML.load_file(File.join(HERE, "products.yml")).fetch("products")
      used = named.map { |p| p["title"] }.to_set
      @products = named.each_with_index.map do |p, i|
        { id: i + 1, sku: p["sku"], title: p["title"], unit: p["unit"], price: p["price_cents"],
          created: Time.utc(2024, 1, 8, 8, 0, 0), active: true }
      end
      while @products.size < PRODUCTS
        item = pick(ITEMS)
        title = "#{pick(BRANDS)} #{item[0]}#{pick(RANGES)}"
        next if used.include?(title)

        used << title
        id = @products.size + 1
        @products << { id: id, sku: format("SKU-%05d", id), title: title, unit: item[1],
                       price: (item[2] * (0.85 + (@rnd.rand * 0.3))).round, created: nil, active: true }
      end
      # Products added over time (the later ones by the app's audit, since 2025).
      later = @products.select { |p| p[:created].nil? }
      times = Array.new(later.size) { rand_time(Time.utc(2024, 2, 1), Time.utc(2026, 10, 1)) }.sort
      later.each_with_index { |p, i| p[:created] = times[i] }
      @products.sort_by! { |p| [p[:created], p[:id]] }
      @products.each_with_index { |p, i| p[:id] = i + 1 }
      @products.each { |p| p[:sku] = format("SKU-%05d", p[:id]) unless p[:sku].start_with?("SKU-00") && p[:id] <= 180 }
      # Price lists: three a year since 2025, each changing about a third of the prices.
      @price_lists = [Time.utc(2025, 4, 1, 5), Time.utc(2025, 10, 1, 5), Time.utc(2026, 4, 1, 5), Time.utc(2026, 10, 1, 5)]
      @products.each do |p|
        p[:prices] = [[p[:created], p[:price]]]
        @price_lists.each do |at|
          next if at < p[:created] || @rnd.rand > 0.35

          p[:prices] << [at, (p[:prices].last[1] * (0.97 + (@rnd.rand * 0.12))).round]
        end
        p[:price] = p[:prices].last[1]
        p[:updated] = p[:prices].last[0]
        if @rnd.rand < 0.05 && p[:created] < Time.utc(2026, 6, 1)
          p[:retired] = rand_time([p[:created] + (60 * 86_400), Time.utc(2025, 2, 1)].max, Time.utc(2026, 11, 1))
          p[:active] = false
          p[:updated] = [p[:updated], p[:retired]].max
        end
      end
      @selling = @products.select { |p| p[:active] }
    end

    def price_at(p, at) = p[:prices].reverse.find { |t, _| t <= at }&.last || p[:prices].first[1]

    def product_history
      @products.each do |p|
        list = "import:pricelist-#{p[:created].strftime('%Y-%m')}.csv"
        if p[:created] >= Time.utc(2025, 1, 20)
          app_audit(p[:created], "products", p[:id], "insert", list,
                    { "id" => p[:id], "sku" => p[:sku], "unit" => p[:unit], "price_cents" => p[:prices].first[1], "active" => true,
                      "created_at" => p[:created].utc.iso8601(3), "updated_at" => p[:created].utc.iso8601(3),
                      "name" => (p[:created] < Time.utc(2026, 1, 12) ? p[:title] : nil), "title" => p[:title] }.compact)
        end
        p[:prices].drop(1).each do |at, price|
          next if at < Time.utc(2025, 1, 20)

          app_audit(at, "products", p[:id], "update", "import:pricelist-#{at.strftime('%Y-%m')}.csv",
                    { "price_cents" => price, "updated_at" => at.utc.iso8601(3) })
        end
        if p[:retired] && p[:retired] >= Time.utc(2025, 1, 20)
          app_audit(p[:retired], "products", p[:id], "update", "key:#{@keys['console']}", { "active" => false, "updated_at" => p[:retired].utc.iso8601(3) })
        end
      end
    end

    # --- keys ----------------------------------------------------------------------------------------

    def keys
      rows = []
      add = lambda do |label, kind, customer_id, created, token = nil|
        token ||= (kind == "staff" ? "sk_" : "ck_") + Digest::SHA256.hexdigest("crateline-production-#{label}")[0, 32]
        rows << { id: rows.size + 1, label: label, kind: kind, customer_id: customer_id, created: created,
                  digest: Digest::SHA256.hexdigest(token) }
        rows.last[:id]
      end
      @keys = {}
      STAFF.each { |s| @keys[s] = add.call(s, "staff", nil, Time.utc(2024, 1, 8, 8)) }
      @console_keys = CONSOLE.map { |n| add.call("console-#{n}", "staff", nil, rand_time(Time.utc(2024, 2, 1), Time.utc(2026, 6, 1))) }
      @keys["console"] = @console_keys.first
      dev = YAML.load_file(Rails.root.join("db/seeds/dev_keys.yml")).fetch("keys")
      codes = @customers.to_h { |c| [c[:code], c[:id]] }
      dev.each { |k| add.call(k["label"], k["kind"], codes[k["customer"]], Time.utc(2025, 1, 6, 10), k["token"]) }
      @customers.each do |c|
        c[:keys] = %w[a b].map { |s| add.call("#{c[:code].downcase}-#{s}", "customer", c[:id], c[:created]) }
        c[:keys] << add.call("#{c[:code].downcase}-c", "customer", c[:id], rand_time(c[:created], NOW)) if @rnd.rand < 0.1
      end
      @key_rows = rows
      @customers.each { |c| customer_history(c, @keys) }
    end

    # --- orders ----------------------------------------------------------------------------------------

    def orders
      times = Array.new(ORDERS) { rand_time(ORDERS_FROM, NOW - 600) }.sort
      @orders = []
      @lines = []
      per_customer = Hash.new(0)
      line_id = 0
      warehouse = "key:#{@keys['warehouse']}"
      times.each do |placed|
        open = @customers.select do |c|
          c[:created] < placed && !(c[:status] == "closed" && c[:status_at] && c[:status_at] < placed)
        end
        c = weighted(open)
        id = @orders.size + 1
        actor = "key:#{pick(c[:keys])}"
        per_customer[c[:id]] += 1
        o = { id: id, customer: c, reference: format("PO-%05d", 1000 + per_customer[c[:id]]), placed: placed,
              status: "draft", submitted: nil, total: 0, created: placed, updated: placed }
        audit(placed, "orders", id, "insert", actor,
              { "id" => id, "customer_id" => c[:id], "reference" => o[:reference], "status" => "draft", "placed_at" => js(placed),
                "submitted_at" => nil, "total_cents" => 0, "created_at" => js(placed), "updated_at" => js(placed) })
        at = placed
        products = @selling.select { |p| p[:created] < placed && (!p[:retired] || p[:retired] > placed) }
        n = [1, 2, 2, 3, 3, 3, 4, 4, 5, 6][@rnd.rand(10)]
        products.sample(n, random: @rnd).each do |p|
          at += 20 + @rnd.rand(240)
          qty = 1 + @rnd.rand(20)
          price = price_at(p, at)
          line_id += 1
          @lines << [line_id, id, p[:id], qty, price, qty * price, sql_ts(at), sql_ts(at)]
          o[:total] += qty * price
          # The line's save touches the order (belongs_to touch), then the controller saves its total.
          audit(at, "orders", id, "update", actor, { "updated_at" => js(at) })
          at += 0.004
          audit(at, "orders", id, "update", actor, { "total_cents" => o[:total], "updated_at" => js(at) })
          o[:updated] = at
        end
        o[:lines] = n
        age = NOW - placed
        held_from = c[:status] == "on_hold" ? c[:status_at] : nil
        if age < 3 * 3600 && @rnd.rand < 0.6
          @orders << o
          next
        end
        if @rnd.rand < 0.025 || (age > 3 * 86_400 && @rnd.rand < 0.004)
          if @rnd.rand < 0.6 && age > 86_400
            at = rand_time(o[:updated] + 600, [o[:updated] + (2 * 86_400), NOW].min)
            o[:status] = "cancelled"
            audit(at, "orders", id, "update", actor, { "status" => "cancelled", "updated_at" => js(at) })
            o[:updated] = at
          end
          @orders << o
          next
        end
        at = [o[:updated] + 60 + @rnd.rand(6 * 3600), NOW - 60].min
        o[:status] = "submitted"
        o[:submitted] = at
        audit(at, "orders", id, "update", actor, { "status" => "submitted", "submitted_at" => js(at), "updated_at" => js(at) })
        o[:updated] = at
        o[:on_hold] = held_from && at >= held_from
        unless o[:on_hold]
          pick_at = Time.utc(at.year, at.month, at.day, 6) + 86_400 + @rnd.rand(4 * 3600)
          if pick_at < NOW
            o[:status] = "picking"
            audit(pick_at, "orders", id, "update", warehouse, { "status" => "picking", "updated_at" => js(pick_at) })
            o[:updated] = pick_at
            ship_at = pick_at + (3 * 3600) + @rnd.rand(8 * 3600)
            if ship_at < NOW
              o[:status] = "shipped"
              audit(ship_at, "orders", id, "update", warehouse, { "status" => "shipped", "updated_at" => js(ship_at) })
              o[:updated] = ship_at
            end
          end
        end
        @orders << o
      end
    end

    def weighted(list)
      total = list.sum { |c| c[:weight] }
      x = @rnd.rand * total
      list.each { |c| return c if (x -= c[:weight]) <= 0 }
      list.last
    end

    # --- invoices and payments --------------------------------------------------------------------------

    def invoices
      @invoices = []
      @payments = []
      counters = Hash.new(0)
      finance = "key:#{@keys['finance']}"
      issued = @orders.select { |o| o[:submitted] && !o[:on_hold] }.map { |o| [o, o[:submitted] + 2 + @rnd.rand(90)] }
      issued.select! { |_, at| at < NOW }
      issued.sort_by! { |_, at| at }
      issued.each do |o, at|
        id = @invoices.size + 1
        counters[at.year] += 1
        due = at.to_date + 30
        inv = { id: id, order: o, customer: o[:customer], number: format("INV-%04d-%06d", at.year, counters[at.year]),
                issued: at, due: due, total: o[:total], status: "issued", updated: at, downloaded: nil }
        row = { "id" => id, "order_id" => o[:id], "customer_id" => o[:customer][:id], "number" => inv[:number], "status" => "issued",
                "issued_at" => js(at), "due_on" => due.iso8601, "total_cents" => o[:total], "created_at" => js(at), "updated_at" => js(at) }
        row["downloaded_at"] = nil if at >= DOWNLOADS
        audit(at, "invoices", id, "insert", "job:IssueInvoiceJob", row)
        if at >= DOWNLOADS && @rnd.rand < 0.55
          dl = at + 600 + @rnd.rand(5 * 86_400)
          if dl < NOW
            inv[:downloaded] = dl
            audit(dl, "invoices", id, "update", "key:#{pick(o[:customer][:keys])}", { "downloaded_at" => js(dl) })
          end
        end
        paid_on = due - 25 + @rnd.rand(40)
        late_payer = o[:customer][:status] != "active" && @rnd.rand < 0.7
        if !late_payer && @rnd.rand < 0.95 && Time.utc(paid_on.year, paid_on.month, paid_on.day, 7) < NOW - 86_400
          pat = Time.utc(paid_on.year, paid_on.month, paid_on.day, 7, 30) + @rnd.rand(3600)
          actor = pat >= PAYMENTS ? "import:bank-#{paid_on.iso8601}.csv" : finance
          inv[:status] = "paid"
          inv[:updated] = pat
          audit(pat, "invoices", id, "update", actor, { "status" => "paid", "updated_at" => js(pat) })
          if pat >= PAYMENTS
            @payments << [@payments.size + 1, o[:customer][:id], id, o[:total], (paid_on - 1).iso8601,
                          format("BACS%010d", 4_000_000_000 + (@payments.size * 7919)), sql_ts(pat), sql_ts(pat)]
          end
        end
        @invoices << inv
      end
      # Payments the bank file could not match to an invoice (credit control matches them by hand).
      @customers.sample(40, random: @rnd).each do |c|
        at = rand_time(PAYMENTS + 86_400, NOW - 86_400)
        @payments << [@payments.size + 1, c[:id], nil, 1_000 + @rnd.rand(90_000), at.to_date.iso8601,
                      format("BACS%010d", 4_000_000_000 + (@payments.size * 7919)), sql_ts(at), sql_ts(at)]
      end
    end

    # --- flags, stock, export runs, jobs ------------------------------------------------------------------

    def flags
      @flags = []
      bulk = @customers.select { |c| c[:status] == "active" && c[:created] < Time.utc(2025, 6, 1) }.sample(12, random: @rnd)
      @customers.each do |c|
        %w[bulk_cancel pdf_v2].each do |name|
          created = [c[:created], name == "pdf_v2" ? PDF_V2 : Time.utc(2024, 6, 10, 21)].max + 30
          f = { id: @flags.size + 1, name: name, customer: c, enabled: false, created: created, updated: created }
          if created >= D3_FLAG_TRIGGER
            audit(created, "feature_flags", f[:id], "insert", nil,
                  { "id" => f[:id], "name" => name, "customer_id" => c[:id], "enabled" => false,
                    "created_at" => js(created), "updated_at" => js(created) })
          end
          on_at = if name == "pdf_v2" then rand_time([created, PDF_V2].max + 3600, Time.utc(2026, 4, 30))
                  elsif bulk.include?(c) then rand_time([created, Time.utc(2024, 7, 1)].max, Time.utc(2026, 10, 1))
                  end
          if on_at && on_at < NOW
            f[:enabled] = true
            f[:updated] = on_at
            audit(on_at, "feature_flags", f[:id], "update", "key:#{pick(@console_keys)}", { "enabled" => true, "updated_at" => js(on_at) }) if on_at >= D3_FLAG_TRIGGER
          end
          @flags << f
        end
      end
    end

    def stock
      stocked = @selling.select { |p| p[:created] < Time.utc(2026, 1, 1) }.sample(45, random: @rnd).sort_by { |p| p[:id] }
      ids = stocked.map { |p| p[:id] }.to_set
      reserved = Hash.new(0)
      @orders.select { |o| o[:status] == "submitted" }.each do |o|
        @lines.select { |l| l[1] == o[:id] && ids.include?(l[2]) }.each { |l| reserved[l[2]] += l[3] }
      end
      @stock = stocked.map do |p|
        at = rand_time(NOW - (3 * 86_400), NOW - 3600)
        [p[:id], reserved[p[:id]] + 12 + @rnd.rand(300), reserved[p[:id]], sql_ts(Time.utc(2026, 2, 2, 21, 30)), sql_ts(at)]
      end
    end

    def export_runs
      @runs = []
      month = Time.utc(2024, 12, 1)
      while month < Time.utc(2026, 11, 1)
        nxt = Time.utc(month.year + (month.month == 12 ? 1 : 0), (month.month % 12) + 1, 1)
        count = @invoices.select { |i| i[:issued] >= month && i[:issued] < nxt }.map { |i| i[:customer][:id] }.uniq.size
        started = nxt + (2 * 3600) + @rnd.rand(120)
        tag = month.strftime("%Y-%m")
        if tag == "2026-03"
          failed = started + 1_380 + @rnd.rand(600)
          @runs << [@runs.size + 1, tag, "failed", (count * 0.6).round, sql_ts(started), sql_ts(failed), "/srv/exports/#{tag}",
                    "batch-01:#{40_000 + @rnd.rand(20_000)}", sql_ts(started), sql_ts(failed)]
          started = failed + 1_900
        end
        finished = started + (count * 0.05) + 1_500 + @rnd.rand(900)
        @runs << [@runs.size + 1, tag, "done", count, sql_ts(started), sql_ts(finished), "/srv/exports/#{tag}",
                  "batch-01:#{40_000 + @rnd.rand(20_000)}", sql_ts(started), sql_ts(finished)]
        month = nxt
      end
    end

    def jobs
      @jobs = []
      recent = @orders.select { |o| o[:submitted] && o[:submitted] > NOW - (3 * 86_400) }
      recent.each do |o|
        run = o[:submitted]
        @jobs << ["IssueInvoiceJob", JSON.generate(order_id: o[:id]), "done", sql_ts(run), 1, "worker-0#{1 + @rnd.rand(3)}:#{3000 + @rnd.rand(900)}",
                  sql_ts(run + 1), sql_ts(run + 2), nil, sql_ts(run), sql_ts(run + 2)]
      end
      7.downto(1) do |d|
        run = Time.utc(NOW.year, NOW.month, NOW.day, 1) - ((d - 1) * 86_400)
        @jobs << ["RefreshBalancesJob", "{}", "done", sql_ts(run), 1, "worker-01:#{3000 + @rnd.rand(900)}", sql_ts(run + 1),
                  sql_ts(run + 7), nil, sql_ts(run), sql_ts(run + 7)]
      end
      @jobs.sort_by! { |j| j[3] }
    end

    # --- writing it ----------------------------------------------------------------------------------------

    def trail
      product_history
      copy("customers", %w[id account_code name legal_name email region status created_at updated_at credit_limit_cents contact_name contact_phone],
           @customers.map { |c| [c[:id], c[:code], c[:name], c[:legal], c[:email], c[:region], c[:status], sql_ts(c[:created]), sql_ts(c[:updated]),
                                 c[:limit], c[:contact_name], c[:contact_phone]] })
      copy("products", %w[id sku unit price_cents active created_at updated_at title],
           @products.map { |p| [p[:id], p[:sku], p[:unit], p[:price], p[:active], sql_ts(p[:created]), sql_ts(p[:updated]), p[:title]] })
      copy("api_keys", %w[id token_digest customer_id kind label created_at updated_at],
           @key_rows.map { |k| [k[:id], k[:digest], k[:customer_id], k[:kind], k[:label], sql_ts(k[:created]), sql_ts(k[:created])] })
      copy("orders", %w[id customer_id reference status placed_at submitted_at total_cents created_at updated_at],
           @orders.map { |o| [o[:id], o[:customer][:id], o[:reference], o[:status], sql_ts(o[:placed]), o[:submitted] && sql_ts(o[:submitted]),
                              o[:total], sql_ts(o[:created]), sql_ts(o[:updated])] })
      copy("order_lines", %w[id order_id product_id quantity unit_price_cents line_total_cents created_at updated_at], @lines)
      copy("invoices", %w[id order_id customer_id number status issued_at due_on total_cents created_at updated_at downloaded_at],
           @invoices.map { |i| [i[:id], i[:order][:id], i[:customer][:id], i[:number], i[:status], sql_ts(i[:issued]), i[:due].iso8601, i[:total],
                                sql_ts(i[:issued]), sql_ts(i[:updated]), i[:downloaded] && sql_ts(i[:downloaded])] })
      copy("payments", %w[id customer_id invoice_id amount_cents received_on bank_reference created_at updated_at], @payments)
      copy("feature_flags", %w[id name customer_id enabled created_at updated_at],
           @flags.map { |f| [f[:id], f[:name], f[:customer][:id], f[:enabled], sql_ts(f[:created]), sql_ts(f[:updated])] })
      copy("stock_levels", %w[product_id on_hand reserved created_at updated_at], @stock)
      copy("export_runs", %w[id month status statements started_at finished_at output_dir runner created_at updated_at], @runs)
      copy("jobs", %w[job_class arguments status run_at attempts locked_by locked_at finished_at last_error created_at updated_at], @jobs)
      @events.sort_by! { |e| [e[0], e[1]] }
      copy("audit.audit_events", %w[id subject_table subject_id action actor changed occurred_at],
           @events.each_with_index.map { |e, i| [i + 1, e[2], e[3], e[4], e[5], JSON.generate(e[6]), "#{sql_ts(e[0])}+00"] })
    end

    def sequences
      %w[customers products api_keys orders order_lines invoices payments feature_flags export_runs jobs].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
      @conn.execute("SELECT setval('audit.audit_events_id_seq', (SELECT max(id) FROM audit.audit_events))")
    end

    # Last night's refresh (01:00 on the 30th), as RefreshBalancesJob ran it.
    def balances
      Credit::RefreshBalances.call(today: Date.new(2026, 11, 30))
      @conn.execute("UPDATE customer_balances SET refreshed_at = '2026-11-30 01:00:06.418213'")
    end

    # --- credit control and price lists (their own generator, so the rows above stay as they are) -------

    # Credit holds of the customers on hold (those held before holds were recorded as shift 0029's
    # backfill wrote them), and the weekly dunning runs since June 2026, as Credit::Dunning decides them.
    def credit_control
      rnd = Random.new(20_260_511)
      credit = "key:#{@keys['credit']}"
      notes = { "overdue" => ["three invoices over 60 days; promised payment twice", "overdue since the summer, no reply to the final notice"],
                "over_limit" => ["over the limit after the Christmas order run", "limit review pending with the sales manager"],
                "dispute" => ["disputes short deliveries on two invoices", "disputes the October price rise"],
                "manual" => ["cheque returned unpaid", "company in administration per Companies House"] }
      holds = []
      disputed = {}
      @customers.select { |c| c[:status] == "on_hold" }.each do |c|
        at = c[:status_at]
        if at < CREDIT_HOLDS
          holds << [holds.size + 1, c[:id], "legacy", "on hold before holds were recorded", sql_ts(at), "shift:0029-credit-holds", nil,
                    nil, nil, nil, sql_ts(CREDIT_HOLDS + 60), sql_ts(CREDIT_HOLDS + 60)]
        else
          reason = %w[overdue overdue over_limit dispute manual][rnd.rand(5)]
          disputed[c[:id]] = at.to_date if reason == "dispute"
          review = rnd.rand < 0.5 ? (at.to_date + 14 + rnd.rand(21)).iso8601 : nil
          holds << [holds.size + 1, c[:id], reason, notes[reason][rnd.rand(2)], sql_ts(at), credit, review, nil, nil, nil, sql_ts(at), sql_ts(at)]
        end
      end
      copy("credit_holds", %w[id customer_id reason note placed_at placed_by review_on released_at released_by release_note created_at updated_at], holds)
      copy("dunning_letters", %w[id customer_id stage sent_on overdue_cents outstanding_cents oldest_due_on invoice_numbers sent_by printed_at created_at updated_at],
           dunning_runs(disputed, rnd))
      %w[credit_holds dunning_letters].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
    end

    STAGE_RANK = { "reminder" => 1, "final" => 2, "stop" => 3 }.freeze

    def dunning_runs(disputed, rnd)
      letters = []
      last = {}
      by_customer = @invoices.group_by { |i| i[:customer][:id] }
      day = DUNNING_FROM
      while day < NOW.to_date
        run = Time.utc(day.year, day.month, day.day, 6, 0, 2)
        @customers.sort_by { |c| c[:code] }.each do |c|
          next if c[:status] == "closed" && c[:status_at] && c[:status_at].to_date <= day
          next if disputed[c[:id]] && disputed[c[:id]] <= day

          open = by_customer.fetch(c[:id], []).select do |i|
            i[:issued].to_date < day && !(i[:status] == "paid" && i[:updated].to_date < day)
          end
          overdue = open.select { |i| (day - i[:due]).to_i >= 7 }
          cents = overdue.sum { |i| i[:total] }
          next if overdue.empty? || cents < 2_500

          oldest = overdue.min_by { |i| i[:due] }
          age = (day - oldest[:due]).to_i
          stage = age >= 60 ? "stop" : (age >= 30 ? "final" : "reminder")
          prev = last[c[:id]]
          next if prev && STAGE_RANK[stage] <= STAGE_RANK[prev[0]] && prev[1] > day - 28

          last[c[:id]] = [stage, day]
          at = run + letters.size % 400 * 0.05
          numbers = overdue.sort_by { |i| [i[:due], i[:number]] }.map { |i| i[:number] }
          letters << [letters.size + 1, c[:id], stage, day.iso8601, cents, open.sum { |i| i[:total] }, oldest[:due].iso8601,
                      PG::TextEncoder::Array.new.encode(numbers), "job:DunningLettersJob", sql_ts(at + 40 + rnd.rand(20)), sql_ts(at), sql_ts(at)]
        end
        day += 7
      end
      letters
    end

    # The price lists since the price-list import (shift 0031): October's, applied on the 1st at 05:00
    # (the price changes above), and January's draft, uploaded at the end of November.
    def price_lists
      rnd = Random.new(20_260_713)
      lists = []
      items = []
      october = @price_lists.find { |at| at >= PRICE_LISTS }
      changed = @products.filter_map do |p|
        i = p[:prices].index { |at, _| at == october }
        [p, p[:prices][i][1], p[:prices][i - 1][1]] if i&.positive?
      end
      add_list = lambda do |ref, effective, status, uploaded, applied, rows|
        id = lists.size + 1
        file = "pricelist-#{ref.delete_prefix('PL-')}.csv"
        lists << [id, ref, effective.iso8601, status, file, Digest::SHA256.hexdigest("crateline-#{file}"), rows.size,
                  rows.count { |r| r[1].nil? }, "import:#{file}", applied && sql_ts(applied), applied && "import:#{file}",
                  sql_ts(uploaded), sql_ts(applied || uploaded)]
        rows.sort_by { |r| r[0] }.each do |sku, product_id, title, unit, price, previous|
          items << [items.size + 1, id, sku, product_id, title, unit, price, previous, sql_ts(uploaded), sql_ts(uploaded)]
        end
      end
      add_list.call("PL-2026-10", october.to_date, "applied", october - (6 * 86_400) - rnd.rand(86_400), october,
                    changed.map { |p, price, previous| [p[:sku], p[:id], p[:title], p[:unit], price, previous] })
      selling = @products.select { |p| p[:active] }.sample(@products.size / 3, random: rnd)
      rows = selling.map { |p| [p[:sku], p[:id], p[:title], p[:unit], (p[:price] * (1.02 + (rnd.rand * 0.06))).round, p[:price]] }
      titles = @products.map { |p| p[:title] }.to_set
      fresh = []
      while fresh.size < 6
        item = ITEMS[rnd.rand(ITEMS.size)]
        title = "#{BRANDS[rnd.rand(BRANDS.size)]} #{item[0]}#{RANGES[rnd.rand(RANGES.size)]}"
        next if titles.include?(title)

        titles << title
        fresh << [format("SKU-%05d", @products.size + fresh.size + 1), nil, title, item[1], (item[2] * (1.05 + (rnd.rand * 0.1))).round, nil]
      end
      add_list.call("PL-2027-01", Date.new(2027, 1, 4), "draft", Time.utc(2026, 11, 26, 10, 14) + rnd.rand(3600), nil, rows + fresh)
      copy("price_lists", %w[id reference effective_on status source_file source_digest items_count new_products_count uploaded_by applied_at applied_by created_at updated_at], lists)
      copy("price_list_items", %w[id price_list_id sku product_id title unit price_cents previous_cents created_at updated_at], items)
      %w[price_lists price_list_items].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
    end

    # --- warehouse: bins, pick waves, stock movements and counts (their own generator) ----------------------

    PICK_WAVES = Date.new(2026, 8, 4)                  # the first waves, the morning after shift 0033
    STOCK_MOVEMENTS = Time.utc(2026, 8, 17, 21, 0, 0)  # shift 0034: movements recorded from here on
    STOCK_BINS = Time.utc(2026, 9, 14, 21, 0, 0)       # shift 0035
    STOCK_FILES = Time.utc(2026, 10, 5, 21, 0, 0)      # shift 0036: fortnightly counts imported from here on
    SHORTS = %w[no_stock no_stock damaged not_found].freeze

    # The warehouse since the pick waves (shift 0033): a wave per region each morning at 05:30 for the
    # orders submitted before it, released at once, picked by late morning and dispatched when its last
    # van left; bins for the stocked products; and, from shift 0034, the stock movements the picks,
    # deliveries, returns, write-offs and the fortnightly counts made. Orders submitted today wait for
    # tomorrow's waves. Nothing here is audited.
    def warehouse
      rnd = Random.new(20_260_803)
      staff = "key:#{@keys['warehouse']}"
      stocked = @stock.map(&:first)
      stocked_set = stocked.to_set

      slots = Array.new(stocked.size * 3) do
        format("%s%02d-%d-%s", ("A".."H").to_a[rnd.rand(8)], 1 + rnd.rand(12), 1 + rnd.rand(9), ("A".."D").to_a[rnd.rand(4)])
      end
      slots = slots.uniq.first(stocked.size).sort
      bin_at = sql_ts(STOCK_BINS + 1_800)
      reorder = {}
      bins = stocked.shuffle(random: rnd).zip(slots).each_with_index.map do |(pid, bin), i|
        level = 10 + rnd.rand(30)
        reorder[pid] = (level * 3) + rnd.rand(40)
        [i + 1, pid, bin, (i + 1) * 10, level, reorder[pid], bin_at, bin_at]
      end

      lines_by_order = @lines.group_by { |l| l[1] }
      waved = @orders.select { |o| o[:submitted] && %w[picking shipped].include?(o[:status]) && o[:submitted].to_date + 1 >= PICK_WAVES }
      waves = []
      wave_lines = []
      movements = []
      waved.group_by { |o| [o[:submitted].to_date + 1, REGIONS.index(o[:customer][:region])] }.sort.each do |(pick_on, r), orders|
        region = REGIONS[r]
        cutoff = Time.utc(pick_on.year, pick_on.month, pick_on.day, 5, 30) + rnd.rand(300)
        number = 1
        if rnd.rand < 0.02
          # Planned, then given up (a picker short, a van off the road) and planned again.
          waves << [waves.size + 1, "W-#{pick_on.strftime('%Y%m%d')}-#{region[0].upcase}1", region, "cancelled", pick_on.iso8601, sql_ts(cutoff),
                    0, 0, 0, staff, nil, nil, nil, nil, nil, nil, sql_ts(cutoff), sql_ts(cutoff + 420)]
          cutoff += 600
          number = 2
        end
        released = cutoff + 600 + rnd.rand(600)
        shipped = orders.select { |o| o[:status] == "shipped" }.map { |o| o[:updated] }
        picked = released + 16_200 + rnd.rand(3_600)
        picked = [picked, shipped.min - 600].min if shipped.any?
        picked = nil if picked >= NOW
        dispatched = orders.all? { |o| o[:status] == "shipped" } ? shipped.max : nil
        status = dispatched ? "dispatched" : (picked ? "picked" : "released")
        id = waves.size + 1
        ref = "W-#{pick_on.strftime('%Y%m%d')}-#{region[0].upcase}#{number}"
        picks = Hash.new(0)
        cases = 0
        count = 0
        orders.sort_by { |o| o[:id] }.each do |o|
          lines_by_order.fetch(o[:id], []).each do |line_id, _, pid, qty|
            got = picked ? qty : nil
            why = nil
            if picked && stocked_set.include?(pid) && rnd.rand < 0.012
              got = qty - 1 - rnd.rand([qty, 3].min)
              why = SHORTS[rnd.rand(SHORTS.size)]
            end
            wave_lines << [wave_lines.size + 1, id, o[:id], line_id, pid, qty, got, why, sql_ts(cutoff), sql_ts(picked || released)]
            picks[pid] += got if got && stocked_set.include?(pid)
            cases += qty
            count += 1
          end
        end
        waves << [id, ref, region, status, pick_on.iso8601, sql_ts(cutoff), orders.size, count, cases, staff, sql_ts(released), staff,
                  picked && sql_ts(picked), picked && staff, dispatched && sql_ts(dispatched), dispatched && staff, sql_ts(cutoff),
                  sql_ts(dispatched || picked || released)]
        next unless picked && picked >= STOCK_MOVEMENTS

        picks.each do |pid, n|
          movements << [pid, "pick", -n, ref, id, nil, staff, picked, nil] if n.positive?
        end
      end

      day = STOCK_MOVEMENTS.to_date + 1
      while day < NOW.to_date
        stocked.each do |pid|
          if (day.tuesday? || day.friday?) && rnd.rand < 0.3
            at = Time.utc(day.year, day.month, day.day, 7) + rnd.rand(4 * 3_600)
            movements << [pid, "receipt", reorder[pid] || (60 + rnd.rand(80)), format("DN-%06d", 410_000 + rnd.rand(90_000)), nil, nil, staff, at, nil]
          end
          if rnd.rand < 0.004
            at = Time.utc(day.year, day.month, day.day, 14) + rnd.rand(3 * 3_600)
            movements << [pid, "write_off", -(1 + rnd.rand(4)), nil, nil, ["damaged in handling", "out of date", "crushed on the pallet"][rnd.rand(3)],
                          staff, at, nil]
          end
          if rnd.rand < 0.003
            at = Time.utc(day.year, day.month, day.day, 12) + rnd.rand(4 * 3_600)
            movements << [pid, "return", 1 + rnd.rand(3), format("RET-%05d", 2_000 + rnd.rand(8_000)), nil, "returned unopened", staff, at, nil]
          end
        end
        day += 1
      end

      files = []
      day = Date.new(2026, 10, 11)
      sku = @products.to_h { |p| [p[:id], p[:sku]] }
      while day < NOW.to_date
        name = "stock-count-#{day.strftime('%Y%m%d')}.csv"
        at = Time.utc(day.year, day.month, day.day, 18) + rnd.rand(1_800)
        importer = "import:#{name}"
        fixed = stocked.sample(4 + rnd.rand(6), random: rnd)
        net = 0
        fixed.each do |pid|
          delta = (1 + rnd.rand(4)) * (rnd.rand < 0.65 ? -1 : 1)
          net += delta
          movements << [pid, "count", delta, name, nil, nil, importer, at, files.size + 1]
        end
        problems = rnd.rand < 0.5 ? [{ "line" => 2 + rnd.rand(stocked.size), "sku" => format("SKU-%05d", 1 + rnd.rand(@products.size)),
                                       "message" => "not a stocked product" }] : []
        files << [files.size + 1, name, Digest::SHA256.hexdigest("crateline-#{name}"), day.iso8601, "applied", stocked.size + problems.size,
                  fixed.size, net, JSON.generate(problems), importer, sql_ts(at), sql_ts(at)]
        day += 14
      end
      raise "warehouse: a stocked product without a SKU" unless stocked.all? { |pid| sku[pid] }

      movements.sort_by! { |m| [m[7], m[0]] }
      copy("stock_bins", %w[id product_id bin pick_sequence reorder_level reorder_cases created_at updated_at], bins)
      copy("pick_waves", %w[id reference region status pick_on cutoff_at orders_count lines_count cases_count planned_by released_at released_by
                            picked_at picked_by dispatched_at dispatched_by created_at updated_at], waves)
      copy("wave_lines", %w[id pick_wave_id order_id order_line_id product_id quantity picked_quantity short_reason created_at updated_at], wave_lines)
      copy("stock_files", %w[id source_file source_digest counted_on status rows_count corrections_count net_cases problems imported_by created_at updated_at],
           files)
      copy("stock_movements", %w[id product_id kind quantity reference pick_wave_id note recorded_by occurred_at stock_file_id created_at updated_at],
           movements.each_with_index.map { |m, i| [i + 1, *m[0, 7], sql_ts(m[7]), m[8], sql_ts(m[7]), sql_ts(m[7])] })
      %w[stock_bins pick_waves wave_lines stock_files stock_movements].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
      warn "production: warehouse #{bins.size} bins, #{waves.size} waves, #{wave_lines.size} wave lines, #{movements.size} movements, #{files.size} counts"
    end

    # --- partner events and the key log (their own generator, so the rows above stay as they are) ------

    # Partners' endpoints since the partner feed went live (shift 0037), the order events their orders
    # made and each delivery attempt (shift 0038), and the staff console's key log since shift 0039: keys
    # issued and rotated from the console. One partner is failing now; one answered 410 and is paused.
    def partner_events
      rnd = Random.new(20_260_907)
      live = Time.utc(2026, 10, 12, 21, 0, 0)
      key_log = Time.utc(2026, 10, 26, 21, 0, 0)
      products = @products.to_h { |p| [p[:id], p] }
      lines = @lines.group_by { |l| l[1] }
      vendors = %w[tillpoint.example shopcounter.example epos-hub.example]
      chosen = @customers.select { |c| c[:status] == "active" && c[:created] < live }.sort_by { |c| -c[:weight] }.first(90)
                         .sample(30, random: rnd).sort_by { |c| c[:id] }
      # The partner failing now is the one with the most recent order; the one that went away, another.
      last_order = @orders.group_by { |o| o[:customer][:id] }.transform_values { |os| os.map { |o| o[:updated] }.max }
      failing = chosen.max_by { |c| last_order.fetch(c[:id], NOW - (365 * 86_400)) }
      gone = (chosen - [failing]).sample(random: rnd)
      endpoints = []
      events = []
      deliveries = []
      chosen.each do |c|
        eid = endpoints.size + 1
        created = rand_time(live + 86_400, Time.utc(2026, 11, 13))
        url = "https://#{vendors[rnd.rand(vendors.size)]}/hooks/crateline/#{c[:code].downcase}"
        types = rnd.rand < 0.3 ? %w[order.submitted order.shipped order.cancelled] : []
        mine = @orders.select { |o| o[:customer][:id] == c[:id] }
        paused = false
        times = mine.flat_map { |o| [o[:placed], o[:submitted], o[:updated]].compact }.select { |x| x >= created }.sort
        cut = if c.equal?(failing) then times[-3]
              elsif c.equal?(gone) then times[-2]
              end
        mine.each do |o|
          steps = []
          steps << ["order.created", o[:placed], "draft", nil] if o[:placed] >= created
          steps << ["order.submitted", o[:submitted], "submitted", o[:submitted]] if o[:submitted] && o[:submitted] >= created
          if %w[picking shipped cancelled].include?(o[:status]) && o[:updated] >= created
            steps << ["order.#{o[:status]}", o[:updated], o[:status], o[:submitted]]
          end
          steps.each do |type, at, status, submitted|
            next unless types.empty? || types.include?(type)

            id = events.size + 1
            payload = { version: "2026-09",
                        order: { id: o[:id], reference: o[:reference], status: status, placed_at: o[:placed].utc.iso8601(3),
                                 submitted_at: submitted&.utc&.iso8601(3), total_cents: status == "draft" ? 0 : o[:total],
                                 currency: "GBP", customer: { id: c[:id], account_code: c[:code], name: c[:name] },
                                 lines: status == "draft" ? [] : lines.fetch(o[:id], []).map do |l|
                                   p = products[l[2]]
                                   { sku: p[:sku], title: p[:title], unit: p[:unit], quantity: l[3], unit_price_cents: l[4], line_total_cents: l[5] }
                                 end } }
            attempts = []
            t = at + 0.2 + (rnd.rand * 1.5)
            state = "delivered"
            if c.equal?(failing) && cut && at >= cut
              # The partner's till system stopped answering yesterday: every attempt times out.
              [30, 60, 300, 900, 1800, 3600, 3600, 3600, 3600, 3600, 3600].each do |wait|
                attempts << [t, nil, "Net::ReadTimeout: Net::ReadTimeout with #<TCPSocket:(closed)>", 10_000 + rnd.rand(40)]
                break if t + wait > NOW

                t += wait + (wait * 0.1 * rnd.rand)
              end
              state = attempts.size >= 11 && t + 3600 < NOW ? "dead" : "pending"
              attempts << [t + 3600, nil, attempts.last[2], 10_000 + rnd.rand(40)] if state == "dead"
            elsif c.equal?(gone) && cut && at >= cut
              break if paused # the feed paused the endpoint: nothing more is recorded for it

              paused = true
              attempts << [t, 410, "HTTP 410", 80 + rnd.rand(60)]
              state = "dead"
            else
              if rnd.rand < 0.03
                attempts << [t, [502, 503, 500][rnd.rand(3)], nil, 200 + rnd.rand(800)]
                t += 30 + rnd.rand(3)
              end
              attempts << [t, 200, nil, 40 + rnd.rand(400)]
            end
            attempts.each_with_index do |(when_at, status_code, error, ms), i|
              error ||= "HTTP #{status_code}" unless status_code.to_i.between?(200, 299)
              deliveries << [deliveries.size + 1, id, eid, i + 1, status_code, ms, error, "batch-02:#{51_000 + (eid * 17)}", sql_ts(when_at)]
            end
            last = attempts.last
            delivered = state == "delivered" ? last[0] : nil
            error = state == "delivered" ? nil : (last[2] || "HTTP #{last[1]}")
            nxt = state == "pending" ? last[0] + 1800 : last[0]
            events << [id, o[:id], c[:id], eid, type, JSON.generate(payload), state, attempts.size, sql_ts(nxt), delivered && sql_ts(delivered),
                       error, sql_ts(at), sql_ts(last[0])]
          end
        end
        fail_from = c.equal?(failing) ? events.select { |e| e[3] == eid && e[6] == "pending" }.map { |e| e[11] }.min : nil
        endpoints << [eid, c[:id], url, "whsec_#{Digest::SHA256.hexdigest("crateline-endpoint-#{c[:code]}")[0, 48]}",
                      PG::TextEncoder::Array.new.encode(types), !c.equal?(gone), (c.equal?(gone) ? "the endpoint answered 410 Gone" : nil),
                      fail_from, nil, "key:#{pick(@console_keys)}", sql_ts(created), sql_ts(created)]
      end
      copy("partner_endpoints", %w[id customer_id url secret event_types active paused_reason failing_since secret_rotated_at created_by created_at updated_at], endpoints)
      copy("order_events", %w[id order_id customer_id partner_endpoint_id event_type payload state attempts next_attempt_at delivered_at last_error created_at updated_at], events)
      copy("partner_deliveries", %w[id order_event_id partner_endpoint_id attempt response_status duration_ms error runner attempted_at], deliveries)

      # The key log: keys made since shift 0039 were issued from the console; a few keys were rotated.
      log = []
      @key_rows.select { |k| k[:created] >= key_log }.sort_by { |k| k[:created] }.each do |k|
        log << [k[:id], k[:customer_id], k[:label], k[:kind], "issue", "key:#{pick(@console_keys)}", nil, sql_ts(k[:created])]
      end
      @key_rows.select { |k| k[:kind] == "customer" && k[:created] < key_log && k[:label].end_with?("-a") }.sample(9, random: rnd).each do |k|
        log << [k[:id], k[:customer_id], k[:label], k[:kind], "rotate", "key:#{pick(@console_keys)}",
                ["token pasted into a support ticket", "staff member left the store", "till system replaced", nil][rnd.rand(4)],
                sql_ts(rand_time(key_log + 3600, NOW - 3600))]
      end
      log.sort_by! { |r| r[7] }
      copy("api_key_events", %w[api_key_id customer_id label kind action actor note created_at], log)
      %w[partner_endpoints order_events partner_deliveries api_key_events].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
    end

    # --- catalogue categories and deliveries (shifts 0040-0047) --------------------------------------

    CATEGORIES_AT = Time.utc(2026, 10, 27, 21, 0, 0)   # shift 0040
    DEPOTS_AT = Time.utc(2026, 10, 28, 21, 0, 0)       # shifts 0042 and 0043
    BOOKINGS_FROM = Time.utc(2026, 10, 29, 21, 30, 0)  # shift 0044: the first evening booking ran after it
    EAST_DEPOT_FROM = Date.new(2026, 11, 16)           # east and south moved to the new depot

    # [code, name, [[sub code, sub name, title pattern], ...]]; a product matching no pattern stays uncategorised.
    AISLES = [
      ["dry-goods", "Dry goods", [["dry-goods-cereals", "Cereals and oats", /oats|cornflakes|porridge/i],
                                  ["dry-goods-rice-pasta", "Rice and pasta", /rice|penne|spaghetti|pasta/i],
                                  ["dry-goods-baking", "Flour and sugar", /flour|sugar|honey/i],
                                  ["dry-goods-pulses", "Pulses", /lentils|chickpeas/i]]],
      ["tins-jars", "Tins and jars", [["tins-jars-tins", "Tins", /baked beans|tomatoes|puree|tuna|coconut milk/i],
                                      ["tins-jars-spreads", "Spreads", /jam|peanut butter/i]]],
      ["drinks", "Drinks", [["drinks-hot", "Tea and coffee", /tea|coffee/i],
                            ["drinks-soft", "Soft drinks", /juice|sparkling water|oat drink/i]]],
      ["chilled", "Dairy and eggs", [["chilled-dairy", "Milk, butter and cheese", /milk|butter|cheddar/i],
                                     ["chilled-eggs", "Eggs", /eggs/i]]],
      ["frozen", "Frozen", [["frozen-veg", "Frozen vegetables", /frozen/i]]],
      ["cupboard", "Cupboard", [["cupboard-oils", "Oils and salt", /oil|salt/i],
                                ["cupboard-snacks", "Biscuits and crisps", /biscuits|crisps/i]]]
    ].freeze

    def catalogue
      rnd = Random.new(20_261_027)
      at = sql_ts(CATEGORIES_AT + 1_200)
      categories = []
      patterns = []
      AISLES.each_with_index do |(code, name, subs), i|
        top = categories.size + 1
        categories << [top, code, name, nil, (i + 1) * 10, true, at, at]
        subs.each_with_index do |(sub, sub_name, pattern), j|
          categories << [categories.size + 1, sub, sub_name, top, (j + 1) * 10, true, at, at]
          patterns << [categories.size, pattern]
        end
      end
      copy("product_categories", %w[id code name parent_id position active created_at updated_at], categories)

      # The catalogue team assigned every product in the week after the shift, by hand from the price list.
      # Products added since were assigned as they were added.
      assigners = Array.new(2) { "key:#{@console_keys[rnd.rand(@console_keys.size)]}" }
      items = []
      @products.each do |p|
        # The first match in AISLES order: "Peanut Butter" is a spread before it is dairy.
        hit = patterns.find { |_, re| p[:title].match?(re) }
        next unless hit

        when_at = p[:created] > CATEGORIES_AT ? p[:created] + 600 : CATEGORIES_AT + 86_400 + rnd.rand(5 * 86_400)
        items << [items.size + 1, p[:id], hit[0], assigners[rnd.rand(2)], sql_ts(when_at), sql_ts(when_at)]
      end
      copy("product_category_items", %w[id product_id product_category_id assigned_by created_at updated_at], items)
      %w[product_categories product_category_items].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
    end

    def deliveries
      rnd = Random.new(20_261_028)
      at = sql_ts(DEPOTS_AT + 1_500)
      copy("depots", %w[id code name address postcode phone active created_at updated_at],
           [[1, "MAIN", "Main depot", "Unit 4, Canal Road Trading Estate", "LS12 6AB", "0113 496 0100", true, at, at],
            [2, "EAST", "East depot", "Plot 9, Ferry Lane Business Park", "HU9 1PQ", "01482 496 020", true, at, at]])
      move_at = sql_ts(Time.utc(2026, 11, 9, 14, 20))
      regions = []
      REGIONS.each do |region|
        if %w[east south].include?(region)
          regions << [regions.size + 1, 1, region, "2024-01-08", EAST_DEPOT_FROM.iso8601, at, move_at]
          regions << [regions.size + 1, 2, region, EAST_DEPOT_FROM.iso8601, nil, move_at, move_at]
        else
          regions << [regions.size + 1, 1, region, "2024-01-08", nil, at, at]
        end
      end
      copy("depot_regions", %w[id depot_id region from_on until_on created_at updated_at], regions)

      # Runs: every weekday from the main depot; the east depot runs Monday to Friday too, with smaller vans.
      slots = []
      REGIONS.each_with_index do |region, r|
        [[1, at], [2, move_at]].each do |depot, made|
          next if depot == 2 && !%w[east south].include?(region)

          (1..5).each do |wday|
            # The main depot's east and south runs stay in the table, inactive, after the move.
            active = depot == 2 || !%w[east south].include?(region)
            slots << [slots.size + 1, depot, region, wday, depot == 1 ? "16:00" : "14:30", format("%02d:%02d", 5 + (r / 2), (r % 2) * 30),
                      depot == 1 ? 40 : 28, active, made, active ? made : move_at]
          end
        end
      end
      copy("delivery_slots", %w[id depot_id region weekday cutoff_time departs_time capacity active created_at updated_at], slots)

      # Bookings: every order submitted since the first evening booking, on the run the booking would have
      # chosen (the cut-off the day before; full runs never happened at this volume).
      by_key = slots.group_by { |s| [s[1], s[2], s[3]] }
      bookings = []
      @orders.select { |o| o[:submitted] && o[:submitted] >= BOOKINGS_FROM && %w[submitted picking shipped].include?(o[:status]) }
             .sort_by { |o| [o[:submitted], o[:id]] }.each do |o|
        region = o[:customer][:region]
        day = o[:submitted].to_date + 1
        day += 1 until (1..5).cover?(day.wday)
        depot = %w[east south].include?(region) && day >= EAST_DEPOT_FROM ? 2 : 1
        cutoff = depot == 1 ? 16 : 14.5
        if o[:submitted].hour + (o[:submitted].min / 60.0) >= cutoff && o[:submitted].to_date + 1 == day
          day += 1
          day += 1 until (1..5).cover?(day.wday)
          depot = %w[east south].include?(region) && day >= EAST_DEPOT_FROM ? 2 : 1
        end
        slot = by_key.fetch([depot, region, day.wday]).first
        booked = o[:submitted] < BOOKINGS_FROM + 3600 ? BOOKINGS_FROM + 600 : Time.utc(o[:submitted].year, o[:submitted].month, o[:submitted].day, 18, 30) + rnd.rand(900)
        booked = o[:submitted] + 60 if booked < o[:submitted]
        bookings << [bookings.size + 1, o[:id], slot[0], day.iso8601, "task:deliveries:book", nil, nil, sql_ts(booked), sql_ts(booked)]
      end
      copy("slot_bookings", %w[id order_id delivery_slot_id deliver_on booked_by cancelled_at cancelled_by created_at updated_at], bookings)

      # Shift 0045's backfill gave every wave the main depot; the planner has set it since, by region.
      @conn.execute("UPDATE pick_waves SET depot_id = 1")
      @conn.execute("UPDATE pick_waves SET depot_id = 2 WHERE region IN ('east', 'south') AND pick_on >= '#{EAST_DEPOT_FROM.iso8601}'")
      %w[depots depot_regions delivery_slots slot_bookings].each do |t|
        @conn.execute("SELECT setval(pg_get_serial_sequence('#{t}', 'id'), (SELECT coalesce(max(id), 1) FROM #{t}))")
      end
    end

    # The shift ledger as the releases wrote it: each migration on its own date, by the release host.
    def ledger
      @conn.select_rows("SELECT DISTINCT version FROM shift_ledger ORDER BY version").each_with_index do |(version), i|
        at = Time.utc(version[0, 4].to_i, version[4, 2].to_i, version[6, 2].to_i, 21, 4) + (i * 37)
        @conn.execute(<<~SQL)
          UPDATE shift_ledger
             SET started_at = timestamp '#{sql_ts(at)}' + (step * interval '1.7 seconds'),
                 finished_at = timestamp '#{sql_ts(at)}' + (step * interval '1.7 seconds') + interval '0.9 seconds',
                 runner = 'release-02:#{21_000 + (i * 389)}'
           WHERE version = '#{version}'
        SQL
      end
      @conn.execute("UPDATE ar_internal_metadata SET created_at = '2024-01-08 08:12:00', updated_at = '2024-01-08 08:12:00'")
    end

    def report
      counts = %w[customers products api_keys orders order_lines invoices payments feature_flags stock_levels customer_balances
                  credit_holds dunning_letters price_lists price_list_items partner_endpoints order_events partner_deliveries api_key_events
                  product_categories product_category_items depots depot_regions delivery_slots slot_bookings export_runs jobs shift_ledger]
               .map { |t| "#{t} #{@conn.select_value("SELECT count(*) FROM #{t}")}" }
      puts "production: #{counts.join(', ')}, audit events #{@conn.select_value('SELECT count(*) FROM audit.audit_events')}"
    end
  end
end

Production::Generator.new.call
