require_relative "rules/migrations"

module Shiftctl
  # `shiftctl plan [--root DIR] [--applied V1,V2,... | --applied-file FILE] [--format tsv]`: the pending
  # migrations as a release applies them (ADR 0003): every expand, then every backfill, each group in
  # version order, under the previous version; then every contract under the new one. Refuses a
  # migration a release cannot place. Applied versions come from schema_migrations unless given.
  module Plan
    ORDER = %i[expand backfill contract].freeze
    Result = Struct.new(:pending, :refusals) do
      def by_phase(phase) = pending.select { |m| m.phase == phase }
    end

    module_function

    def compute(ctx, applied)
      applied = applied.to_set
      pending = ctx.migrations.reject { |m| applied.include?(m.version) }
      expanded = ctx.migrations.select { |m| m.phase == :expand }.map(&:shift).compact.to_set
      refusals = []
      pending.each do |m|
        if ctx.legacy_versions.include?(m.version) || !ORDER.include?(m.phase)
          refusals << "REFUSE plan  #{m.rel}: no phase a release can place (expand, backfill or contract)"
        elsif m.phase != :expand && !expanded.include?(m.shift)
          refusals << "REFUSE plan  #{m.rel}: shift #{m.shift} has phase :#{m.phase} but no :expand in this or an earlier release"
        end
      end
      ordered = ORDER.flat_map { |phase| pending.select { |m| m.phase == phase }.sort_by(&:version) }
      Result.new(ordered, refusals)
    end

    def applied_from(ctx, args)
      if (list = Args.take(args, "--applied"))
        list.split(/[\s,]+/).reject(&:empty?)
      elsif (file = Args.take(args, "--applied-file"))
        File.read(file).split(/\s+/).reject(&:empty?)
      else
        ctx.applied_versions
      end
    end

    def run(ctx, args)
      tsv = Args.take(args, "--format") == "tsv"
      result = compute(ctx, applied_from(ctx, args))
      if tsv
        result.pending.each { |m| puts [m.phase, m.version, m.shift, m.rel].join("\t") }
      else
        puts "plan: #{result.pending.size} pending migration(s)"
        result.pending.each_with_index do |m, i|
          puts format("%3d  %-9s %s  %-28s %s", i + 1, m.phase, m.version, m.shift, m.rel)
        end
        puts "     (expand and backfill run while the previous version serves; contract after it has stopped)" if result.pending.any?
      end
      result.refusals.each { |line| puts line }
      warn "plan: #{result.pending.size} pending, #{result.refusals.size} refusal(s)"
      result.refusals.empty? ? 0 : 1
    end
  end
end
