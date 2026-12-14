module Crateline
  # A minimal PDF: one or more A4 pages of Helvetica text lines, uncompressed. Invoices and statements.
  class PdfWriter
    LINES_PER_PAGE = 52

    def self.render(lines) = new(lines).render

    def initialize(lines)
      @lines = lines.map { |line| line.to_s.unicode_normalize(:nfkd).encode("ASCII", invalid: :replace, undef: :replace, replace: "") }
    end

    def render
      pages = @lines.each_slice(LINES_PER_PAGE).to_a
      pages = [[]] if pages.empty?
      objects = ["<< /Type /Catalog /Pages 2 0 R >>", nil, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
      kids = pages.map do |page|
        stream = +"BT /F1 10 Tf 50 800 Td 14 TL\n"
        page.each { |line| stream << "(#{escape(line)}) Tj T*\n" }
        stream << "ET"
        objects << "<< /Length #{stream.bytesize} >>\nstream\n#{stream}\nendstream"
        objects << "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents #{objects.size} 0 R " \
                   "/Resources << /Font << /F1 3 0 R >> >> >>"
        "#{objects.size} 0 R"
      end
      objects[1] = "<< /Type /Pages /Kids [#{kids.join(' ')}] /Count #{kids.size} >>"
      assemble(objects)
    end

    private

    def escape(text) = text.gsub(/[\\()]/) { |c| "\\#{c}" }

    def assemble(objects)
      out = +"%PDF-1.4\n"
      offsets = objects.each_with_index.map do |body, i|
        offset = out.bytesize
        out << "#{i + 1} 0 obj\n#{body}\nendobj\n"
        offset
      end
      xref = out.bytesize
      out << "xref\n0 #{objects.size + 1}\n0000000000 65535 f \n"
      offsets.each { |o| out << format("%010d 00000 n \n", o) }
      out << "trailer\n<< /Size #{objects.size + 1} /Root 1 0 R >>\nstartxref\n#{xref}\n%%EOF\n"
    end
  end
end
