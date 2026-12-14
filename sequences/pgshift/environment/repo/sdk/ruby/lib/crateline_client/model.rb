require "date"
require "time"

class CratelineClient
  # A record the API answered. Declared attributes get a reader that converts the JSON value (times,
  # dates, integers, nested models); every field the API sent, declared or not, is readable with [] and
  # is in to_h, so a field the API adds is usable before the gem knows it:
  #
  #   order["delivery_slot"]
  class Model
    TYPES = %i[string integer time date boolean hash].freeze

    class << self
      def attributes = @attributes ||= (superclass.respond_to?(:attributes) ? superclass.attributes.dup : {})

      # attribute :placed_at, :time; attribute :customer, CustomerRef; attribute :lines, [OrderLine]
      def attribute(name, type = :string)
        attributes[name.to_s] = type
        define_method(name) { read(name.to_s) }
        define_method("#{name}?") { !!read(name.to_s) } if type == :boolean
      end

      def many(rows) = Array(rows).map { |row| new(row) }
    end

    attr_reader :attributes

    def initialize(attributes = {})
      @attributes = (attributes || {}).transform_keys(&:to_s)
      @cache = {}
    end

    def [](name) = @attributes[name.to_s]
    def key?(name) = @attributes.key?(name.to_s)
    def to_h = @attributes.dup
    def ==(other) = other.class == self.class && other.attributes == attributes
    alias eql? ==
    def hash = [self.class, attributes].hash

    def inspect
      shown = self.class.attributes.keys.first(4).map { |k| "#{k}=#{@attributes[k].inspect}" }
      "#<#{self.class.name} #{shown.join(' ')}>"
    end

    private

    def read(name)
      return @cache[name] if @cache.key?(name)

      @cache[name] = Model.convert(@attributes[name], self.class.attributes[name])
    end

    def self.convert(value, type)
      return nil if value.nil?

      case type
      when :string then value.to_s
      when :integer then Integer(value)
      when :time then value.is_a?(Time) ? value : Time.iso8601(value.to_s)
      when :date then value.is_a?(Date) ? value : Date.iso8601(value.to_s)
      when :boolean then value == true || value.to_s == "true"
      when :hash then value.to_h
      when Array then Array(value).map { |v| convert(v, type.first) }
      when Class then value.is_a?(type) ? value : type.new(value)
      else value
      end
    end
  end

  # Amounts are integer cents in the API; Money formats them the way our documents do.
  module Money
    module_function

    # 123456 => "1,234.56"; -500 => "-5.00"
    def format(cents)
      return nil if cents.nil?

      sign = cents.negative? ? "-" : ""
      units, rest = cents.abs.divmod(100)
      "#{sign}#{units.to_s.reverse.scan(/\d{1,3}/).join(',').reverse}.#{rest.to_s.rjust(2, '0')}"
    end
  end
end
