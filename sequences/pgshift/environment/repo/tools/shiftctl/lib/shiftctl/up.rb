require "fileutils"
require "net/http"

module Shiftctl
  # `shiftctl up [--with-exporter] [--foreground NAME]` starts the app's processes from
  # config/processes.yml (web on port, port+1, ...; worker), in the background, logs in log/<name>.<i>.log
  # and pids in tmp/pids/. `shiftctl down` stops them. --foreground NAME runs one process group in the
  # foreground instead.
  module Up
    module_function

    def run(ctx, args)
      foreground = Args.take(args, "--foreground")
      names = %w[web worker]
      names << "exporter" if Args.flag(args, "--with-exporter")
      return run_foreground(ctx, foreground) if foreground

      stop(ctx, quiet: true)
      names.each { |name| start(ctx, name) }
      wait_web(ctx) ? 0 : 1
    end

    def down(ctx, _args)
      stop(ctx)
      0
    end

    def instances(ctx, name, port_base: nil)
      spec = ctx.process(name)
      port = port_base || spec["port"]
      Array.new(Integer(spec.fetch("replicas", 1))) do |i|
        env = ctx.env_for(name)
        env["PORT"] = (port + i).to_s if port
        ["#{name}.#{i}", spec.fetch("command"), env]
      end
    end

    def start(ctx, name, root: ctx.root, port_base: nil, pids: ctx.path("tmp/pids"), logs: ctx.path("log"))
      FileUtils.mkdir_p([pids, logs])
      instances(ctx, name, port_base: port_base).map do |id, command, env|
        pid = Process.spawn(env, command, chdir: root, pgroup: true, in: File::NULL,
                                          out: File.join(logs, "#{id}.log"), err: %i[child out])
        Process.detach(pid)
        File.write(File.join(pids, "#{id}.pid"), pid.to_s)
        puts "up: #{id} pid #{pid}#{" port #{env['PORT']}" if env['PORT']}"
        pid
      end
    end

    def running(ctx, pids: ctx.path("tmp/pids"))
      Dir[File.join(pids, "*.pid")].sort.map do |file|
        pid = File.read(file).to_i
        alive = begin
          Process.kill(0, pid) && true
        rescue Errno::ESRCH, Errno::EPERM
          false
        end
        [File.basename(file, ".pid"), pid, alive]
      end
    end

    def stop(ctx, pids: ctx.path("tmp/pids"), quiet: false)
      running(ctx, pids: pids).each do |id, pid, alive|
        if alive
          begin
            Process.kill("TERM", -pid)
          rescue Errno::ESRCH, Errno::EPERM
            nil
          end
          40.times { break unless alive?(pid); sleep 0.25 }
          Process.kill("KILL", -pid) if alive?(pid)
        end
        File.delete(File.join(pids, "#{id}.pid"))
        puts "down: #{id} pid #{pid}" unless quiet
      end
    end

    def alive?(pid)
      Process.kill(0, pid)
      true
    rescue Errno::ESRCH, Errno::EPERM
      false
    end

    def web_urls(ctx, port_base: nil)
      instances(ctx, "web", port_base: port_base).map { |_, _, env| "http://127.0.0.1:#{env['PORT']}" }
    end

    def wait_web(ctx, port_base: nil, timeout: 90)
      deadline = Process.clock_gettime(Process::CLOCK_MONOTONIC) + timeout
      web_urls(ctx, port_base: port_base).all? do |url|
        loop do
          break true if healthy?(url)
          break (warn("up: #{url} did not answer within #{timeout}s (see log/)") || false) if Process.clock_gettime(Process::CLOCK_MONOTONIC) > deadline

          sleep 0.3
        end
      end
    end

    def healthy?(url)
      Net::HTTP.get_response(URI("#{url}/api/v1/health")).code == "200"
    rescue StandardError
      false
    end

    def run_foreground(ctx, name)
      pids = instances(ctx, name).map do |id, command, env|
        puts "up: #{id} (foreground)"
        Process.spawn(env, command, chdir: ctx.root)
      end
      trap("INT") { pids.each { |p| Process.kill("TERM", p) rescue nil } }
      pids.each { |p| Process.wait(p) }
      0
    end
  end
end
