require "time"

class CratelineClient
  # The cookies the API sets, kept and sent back as a browser would (for any load balancer stickiness in
  # front of the API). One jar per client, for the client's one host: Domain is not checked, Path and
  # expiry are. A cookie set again replaces the old one; Max-Age=0, or an Expires in the past, removes
  # it.
  class CookieJar
    Cookie = Struct.new(:name, :value, :path, :expires_at, :secure) do
      def expired?(now) = expires_at && expires_at <= now

      def matches?(path, secure_request)
        return false if secure && !secure_request

        request_path = path.to_s.split("?", 2).first
        request_path = "/" if request_path.empty?
        cookie_path = self.path.to_s.empty? ? "/" : self.path
        request_path == cookie_path || request_path.start_with?(cookie_path.end_with?("/") ? cookie_path : "#{cookie_path}/")
      end
    end

    def initialize(clock: -> { Time.now })
      @cookies = {}
      @clock = clock
    end

    # Every Set-Cookie line of an answer (an array, as the transport gives them).
    def store(set_cookie_lines)
      Array(set_cookie_lines).each { |line| store_line(line) }
    end

    # The Cookie header for a request to `path`, or nil.
    def header_for(path, secure: false)
      now = @clock.call
      @cookies.delete_if { |_, c| c.expired?(now) }
      sent = @cookies.values.select { |c| c.matches?(path, secure) }
      return nil if sent.empty?

      sent.sort_by { |c| -c.path.to_s.length }.map { |c| "#{c.name}=#{c.value}" }.join("; ")
    end

    def [](name) = @cookies.values.find { |c| c.name == name }&.value
    def size = @cookies.size
    def empty? = @cookies.empty?
    def clear = @cookies.clear
    def to_h = @cookies.values.to_h { |c| [c.name, c.value] }

    private

    def store_line(line)
      pair, *attributes = line.to_s.split(";").map(&:strip)
      name, value = pair.to_s.split("=", 2)
      return if name.nil? || name.empty?

      cookie = Cookie.new(name, value.to_s, "/", nil, false)
      attributes.each { |attribute| apply(cookie, attribute) }
      key = [cookie.name, cookie.path]
      if cookie.expired?(@clock.call)
        @cookies.delete(key)
      else
        @cookies[key] = cookie
      end
    end

    def apply(cookie, attribute)
      key, value = attribute.split("=", 2)
      case key.downcase
      when "path" then cookie.path = value.to_s.empty? ? "/" : value
      when "max-age"
        seconds = Integer(value, exception: false)
        cookie.expires_at = @clock.call + seconds if seconds
      when "expires"
        cookie.expires_at ||= begin
          Time.httpdate(value.to_s)
        rescue ArgumentError
          nil
        end
      when "secure" then cookie.secure = true
      end
    end
  end
end
