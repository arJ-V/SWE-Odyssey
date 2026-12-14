# Partner events and keys, for operators (the staff console does the same through the API): the outbox's
# state, registering an endpoint, sending events again, the reconcile pass, pruning, and keys by label.
# Each runs with the operator's actor `task:<namespace>:<task>`.

namespace :partner_events do
  desc "The outbox per endpoint: pending, dead, failing since, last delivery"
  task status: :environment do
    PartnerEndpoint.includes(:customer).order(:id).each do |e|
      h = PartnerEvents::Endpoints.health(e)
      state = e.active ? (e.failing_since ? "FAILING since #{e.failing_since.utc.iso8601}" : "ok") : "paused (#{e.paused_reason})"
      puts format("%-9s %-55s pending %4d  dead %4d  failures/24h %3d  last ok %s  %s", e.customer.account_code, e.url.truncate(55),
                  h[:pending], h[:dead], h[:failures_24h], h[:last_success_at]&.utc&.iso8601 || "never", state)
    end
  end

  desc "Register a customer's endpoint and print its secret once: partner_events:register[ACCOUNT_CODE,URL]"
  task :register, %i[account_code url] => :environment do |_t, args|
    customer = Customer.find_by!(account_code: args.fetch(:account_code))
    endpoint = PartnerEvents::Endpoints.register!(customer, url: args.fetch(:url), by: "task:partner_events:register")
    puts "endpoint #{endpoint.id} for #{customer.account_code}: #{endpoint.url}"
    puts "secret (shown once): #{endpoint.secret}"
  rescue PartnerEvents::Endpoints::Refused => e
    abort e.message
  end

  desc "Send an endpoint's events again: partner_events:redeliver[ACCOUNT_CODE,FROM,TO,delivered]"
  task :redeliver, %i[account_code from to delivered] => :environment do |_t, args|
    customer = Customer.find_by!(account_code: args.fetch(:account_code))
    endpoint = PartnerEndpoint.find_by!(customer_id: customer.id)
    from = Time.iso8601(args.fetch(:from))
    to = args[:to].present? ? Time.iso8601(args[:to]) : Time.current
    count = PartnerEvents::Redeliver.range!(endpoint, from..to, delivered: args[:delivered] == "delivered")
    puts "#{customer.account_code}: #{count} event(s) queued again"
  rescue PartnerEvents::Redeliver::Refused, ArgumentError => e
    abort e.message
  end

  desc "Record the events writes outside callbacks left out: partner_events:reconcile[HOURS]"
  task :reconcile, [:hours] => :environment do |_t, args|
    Crateline.as_operator("task:partner_events:reconcile") do
      recorded = PartnerEvents::Reconcile.call(since: Integer(args.fetch(:hours, "6")).hours.ago)
      recorded.group_by(&:event_type).sort.each { |type, list| puts "  #{type}: #{list.size}" }
      puts "reconcile: #{recorded.size} event(s) recorded"
    end
  end

  desc "Delete delivered events and attempts past their retention (PartnerEvents::Pruner)"
  task prune: :environment do
    result = PartnerEvents::Pruner.call
    puts "prune: #{result[:events]} event(s), #{result[:deliveries]} attempt(s) deleted"
  end
end

namespace :keys do
  desc "Issue a key: keys:issue[LABEL,ACCOUNT_CODE] (no account code: a staff key); prints the token once"
  task :issue, %i[label account_code] => :environment do |_t, args|
    customer = args[:account_code].present? ? Customer.find_by!(account_code: args[:account_code]) : nil
    issued = StaffConsole::Keys.issue!(kind: customer ? "customer" : "staff", label: args.fetch(:label), customer: customer,
                                       by: "task:keys:issue")
    puts "key #{issued.key.id} #{issued.key.label} (#{issued.key.kind})"
    puts "token (shown once): #{issued.token}"
  rescue StaffConsole::Keys::Refused => e
    abort e.message
  end

  desc "Rotate a key by label: keys:rotate[LABEL,NOTE]; prints the new token once"
  task :rotate, %i[label note] => :environment do |_t, args|
    issued = StaffConsole::Keys.rotate!(ApiKey.find_by!(label: args.fetch(:label)), by: "task:keys:rotate", note: args[:note])
    puts "key #{issued.key.id} #{issued.key.label} rotated"
    puts "token (shown once): #{issued.token}"
  end

  desc "Revoke a key by label: keys:revoke[LABEL,NOTE]"
  task :revoke, %i[label note] => :environment do |_t, args|
    key = StaffConsole::Keys.revoke!(ApiKey.find_by!(label: args.fetch(:label)), by: "task:keys:revoke", note: args[:note])
    puts "key #{key.id} #{key.label} revoked"
  end

  desc "The key log, newest first: keys:log[LABEL_OR_ACCOUNT_CODE]"
  task :log, [:who] => :environment do |_t, args|
    scope = ApiKeyEvent.order(created_at: :desc, id: :desc).limit(50)
    if args[:who].present?
      customer = Customer.find_by(account_code: args[:who])
      scope = customer ? scope.where(customer_id: customer.id) : scope.where(label: args[:who])
    end
    scope.each { |e| puts format("%s  %-7s %-28s %-24s %s", e.created_at.utc.iso8601, e.action, e.label, e.actor, e.note) }
  end
end
