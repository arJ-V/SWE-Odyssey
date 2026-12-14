require "digest"

module Imports
  # A CSV file an operator imports (the ERP's customer export, the buying team's price list). Headers are
  # matched without regard to case, spaces or a byte-order mark, so a file saved from a spreadsheet reads
  # the same as the system's own export; a file without a required header is refused before any row
  # is read. Rows come with their line number in the file, for the operator's report.
  #
  # The app's bundle carries no CSV library (Ruby 3.4 moved csv out of the default gems), so the
  # reading is done here: RFC 4180 fields, quoted or not, with doubled quotes and line breaks inside
  # quotes, and CRLF or LF line ends.
  class CsvFile
    class Invalid < StandardError; end

    Row = Struct.new(:line, :values) do
      def [](key) = values[key.to_s]
      def fetch(key) = values.fetch(key.to_s) { raise Invalid, "line #{line}: no #{key}" }
      def blank?(key) = values[key.to_s].to_s.strip.empty?
    end

    attr_reader :path

    def initialize(path, required:, optional: [])
      @path = path.to_s
      @required = required.map { |h| normalize(h) }
      @optional = optional.map { |h| normalize(h) }
    end

    def name = File.basename(@path)

    # The file's sha256: the same file imported twice is the same digest.
    def digest = Digest::SHA256.file(@path).hexdigest

    def rows
      @rows ||= begin
        records = self.class.parse(File.read(@path, encoding: "bom|utf-8"))
        raise Invalid, "#{name}: the file is empty" if records.empty?

        (_, header), *body = records
        headers = header.map { |h| normalize(h) }
        missing = @required - headers
        raise Invalid, "#{name}: no #{missing.join(', ')} column(s)" if missing.any?

        known = @required + @optional
        body.reject { |_, fields| fields.all? { |f| f.to_s.strip.empty? } }.map do |line, fields|
          raise Invalid, "#{name}: line #{line} has #{fields.size} fields, the header #{headers.size}" if fields.size > headers.size

          Row.new(line, headers.zip(fields).to_h.slice(*known).transform_values { |v| v&.strip })
        end
      end
    end

    # [[line, [field, ...]], ...] for `text`, each record with the line it starts on.
    def self.parse(text)
      records = []
      fields = []
      field = +""
      quoted = false
      line = start = 1
      i = 0
      while i < text.length
        c = text[i]
        if quoted
          if c == '"' && text[i + 1] == '"'
            field << '"'
            i += 1
          elsif c == '"'
            quoted = false
          else
            line += 1 if c == "\n"
            field << c
          end
        elsif c == '"' && field.empty?
          quoted = true
        elsif c == ","
          fields << field
          field = +""
        elsif c == "\n" || c == "\r"
          i += 1 if c == "\r" && text[i + 1] == "\n"
          records << [start, fields << field] unless fields.empty? && field.empty?
          fields = []
          field = +""
          line += 1
          start = line
        else
          field << c
        end
        i += 1
      end
      raise Invalid, "line #{start}: a quoted field is not closed" if quoted

      records << [start, fields << field] unless fields.empty? && field.empty?
      records
    end

    # One CSV line for `values`: fields quoted when they hold a comma, a quote or a line break.
    def self.line(values)
      values.map do |v|
        text = v.to_s
        text.match?(/[",\r\n]/) ? "\"#{text.gsub('"', '""')}\"" : text
      end.join(",") + "\n"
    end

    # "1,234.50" or "£1234.5" in pounds, as pence. Raises Invalid for anything else.
    def self.pence(value, line:, column:)
      text = value.to_s.delete(",").delete_prefix("£").strip
      raise Invalid, "line #{line}: #{column} #{value.inspect} is not an amount" unless text.match?(/\A\d+(\.\d{1,2})?\z/)

      (BigDecimal(text) * 100).to_i
    end

    private

    def normalize(header) = header.to_s.strip.downcase.gsub(/[^a-z0-9]+/, "_").delete_suffix("_")
  end
end
