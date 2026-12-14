require "fileutils"

module Credit
  # Sends unprinted letters to the print vendor: one PDF each in the print directory
  # (CRATELINE_PRINT_DIR, default tmp/print/<date>), which the vendor collects every evening, and the
  # letter stamped printed_at. Letters are rendered from LetterText with the customer as it is now.
  class LetterPrinting
    def self.call(letters = nil, dir: default_dir) = new(dir).call(letters)

    def self.default_dir = File.join(ENV.fetch("CRATELINE_PRINT_DIR", Rails.root.join("tmp/print").to_s), Date.current.iso8601)

    def initialize(dir)
      @dir = dir
    end

    def call(letters = nil)
      letters = (letters || DunningLetter.unprinted.order(:id)).to_a
      return 0 if letters.empty?

      FileUtils.mkdir_p(@dir)
      ActiveRecord::Associations::Preloader.new(records: letters, associations: :customer).call
      letters.each { |letter| File.binwrite(File.join(@dir, letter.file_name), render(letter)) }
      DunningLetter.where(id: letters.map(&:id)).update_all(printed_at: Time.current)
      letters.size
    end

    def render(letter) = Crateline::PdfWriter.render(LetterText.lines(letter))
  end
end
