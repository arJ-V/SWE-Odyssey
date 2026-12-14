class CratelineClient
  # One page of a list: its records and the meta the API answered ({"page", "per"}). The API gives no
  # total; a page shorter than `per` is the last one.
  class Page
    include Enumerable

    attr_reader :records, :page, :per

    def initialize(records, meta)
      @records = records
      meta ||= {}
      @page = Integer(meta["page"] || 1)
      @per = Integer(meta["per"] || records.size)
    end

    def each(&block) = records.each(&block)
    def size = records.size
    def empty? = records.empty?
    def last? = records.size < per || records.empty?
    def next_page = last? ? nil : page + 1
  end

  # Every record of a list, page after page, fetched as they are needed:
  #
  #   client.orders.each(status: "submitted").first(10)
  #   client.invoices.each(overdue: true).sum(&:total_cents)
  #
  # A list that changes while it is read (new orders arrive first: lists are newest first) can show a
  # record twice across pages; `uniq(&:id)` if that matters.
  class Lister
    include Enumerable

    PER = 200

    def initialize(per: PER, &fetch)
      @per = per
      @fetch = fetch
    end

    def each
      return enum_for(:each) unless block_given?

      number = 1
      loop do
        page = @fetch.call(number, @per)
        page.each { |record| yield record }
        break unless (number = page.next_page)
      end
    end

    # The pages themselves, for progress or checkpoints.
    def pages
      return enum_for(:pages) unless block_given?

      number = 1
      loop do
        page = @fetch.call(number, @per)
        yield page
        break unless (number = page.next_page)
      end
    end
  end
end
