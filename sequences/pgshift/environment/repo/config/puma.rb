# Puma for one `web` process (config/processes.yml): single mode, RAILS_MAX_THREADS threads, on PORT.
threads_count = ENV.fetch("RAILS_MAX_THREADS", "8").to_i
threads threads_count, threads_count
bind "tcp://127.0.0.1:#{ENV.fetch("PORT", "3000")}"
environment ENV.fetch("RAILS_ENV", "development")
pidfile ENV["PIDFILE"] if ENV["PIDFILE"]
