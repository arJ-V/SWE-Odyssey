require "socket"

module PartnerEvents
  # The partner feed (bin/partner-feed): waits on NOTIFY order_events, and every POLL seconds in any
  # case, then sends what is due (PartnerEvents::Claims, PartnerEvents::Delivery) until nothing is.
  #
  # LISTEN belongs to a database session: the notification goes to the server connection that ran
  # LISTEN. The feed therefore keeps one connection checked out for its whole life and needs a primary
  # URL on which a client keeps its server connection (the session pool, as the worker uses). Before it
  # starts, it checks that a notification sent from another connection reaches it, and stops otherwise.
  class Feed
    POLL = 5
    BATCH = 20
    CHECK_WAIT = 3

    class NotListening < StandardError; end

    def initialize(runner: Delivery.default_runner, poll: POLL, batch: BATCH, logger: Rails.logger)
      @runner = runner
      @poll = poll
      @batch = batch
      @logger = logger
      @stop = false
    end

    def stop! = @stop = true

    def run
      %w[INT TERM].each { |sig| trap(sig) { @stop = true } }
      listener = ApplicationRecord.connection_pool.checkout
      pg = listener.raw_connection
      pg.exec("LISTEN #{OrderEvent::CHANNEL}")
      check_listening!(pg)
      @logger.info("partner feed #{@runner}: listening on #{OrderEvent::CHANNEL}")
      until @stop
        drain
        wait(pg)
      end
    ensure
      Claims.release(runner: @runner) rescue nil
      if listener
        pg&.exec("UNLISTEN *") rescue nil
        ApplicationRecord.connection_pool.checkin(listener)
      end
    end

    # The health check (`bin/partner-feed --check`): whether LISTEN works on this process's connection,
    # and the backlog per endpoint. Not ok when LISTEN does not, or an endpoint has failed for an hour.
    def check
      lines = []
      # As run does: LISTEN on a connection of its own, NOTIFY from another.
      listener = ApplicationRecord.connection_pool.checkout
      listening = begin
        listener.raw_connection.exec("LISTEN #{OrderEvent::CHANNEL}")
        check_listening!(listener.raw_connection)
        lines << "listen: ok"
        true
      rescue NotListening => e
        lines << "listen: FAILED (#{e.message})"
        false
      ensure
        listener.raw_connection.exec("UNLISTEN *") rescue nil
        ApplicationRecord.connection_pool.checkin(listener)
      end
      stuck = PartnerEndpoint.active.where(failing_since: ...1.hour.ago).includes(:customer).to_a
      OrderEvent.pending.group(:partner_endpoint_id).minimum(:created_at).each do |endpoint_id, oldest|
        lines << "endpoint #{endpoint_id}: oldest pending event from #{oldest.utc.iso8601}"
      end
      stuck.each { |e| lines << "endpoint #{e.id} (#{e.customer.account_code}): failing since #{e.failing_since.utc.iso8601}" }
      { ok: listening && stuck.empty?, lines: lines }
    end

    # Sends everything that is due now; returns how many attempts were made.
    def drain
      sent = 0
      loop do
        events = Rails.application.executor.wrap { Claims.claim(runner: @runner, limit: @batch) }
        break if events.empty?

        events.each do |event|
          result = Rails.application.executor.wrap { Delivery.call(event, runner: @runner) }
          sent += 1
          log(result)
        end
        break if @stop
      end
      sent
    end

    private

    def wait(pg)
      pg.wait_for_notify(@poll) do
        # Any notification means "look again"; take the others that are already queued.
        nil while pg.wait_for_notify(0)
      end
    end

    def check_listening!(pg)
      token = "feed-check:#{@runner}:#{Process.clock_gettime(Process::CLOCK_MONOTONIC)}"
      ApplicationRecord.connection_pool.with_connection do |c|
        c.execute("SELECT pg_notify(#{c.quote(OrderEvent::CHANNEL)}, #{c.quote(token)})")
      end
      deadline = Process.clock_gettime(Process::CLOCK_MONOTONIC) + CHECK_WAIT
      while (left = deadline - Process.clock_gettime(Process::CLOCK_MONOTONIC)).positive?
        got = nil
        pg.wait_for_notify(left) { |_channel, _pid, payload| got = payload }
        return if got == token
      end
      raise NotListening, "LISTEN #{OrderEvent::CHANNEL} did not receive its own check: the feed needs a session " \
                          "connection to the primary (the worker's pool)"
    end

    def log(result)
      line = "partner feed: #{result.outcome} event #{result.event_id} status=#{result.status.inspect} #{result.duration_ms}ms"
      line += " #{result.error}" if result.error
      result.outcome == :delivered ? @logger.info(line) : @logger.warn(line)
    end
  end
end
