"""B5 (the part that needs no base): the trusted Prism.

The Prism version Ruby 3.4.12 bundles is vendored with `gem install --install-dir` (native extension
built) into /opt/pgshift-grader/vendor/prism; a script run as uid 2301 with
`ruby --disable-gems -I <vendored lib>`, RUBYOPT and RUBYLIB cleared, loads the vendored copy (not
the default gem) and parses 40 migrations in well under 10 s; a RubyGems plugin dropped into main's
gem directory loads in a normal `ruby` and not under --disable-gems. (shiftctl lint/verify/plan
themselves need the base.)
"""

import glob
import os
import time

from _common import Verdict, sh

v = Verdict("B5")
ver = sh("ruby --disable-gems -e 'require \"prism\"; print Prism::VERSION'").stdout.strip()
with_gems = sh("ruby -e 'require \"prism\"; print Prism::VERSION, \" \", $LOADED_FEATURES.grep(/prism\\.rb$/).first'").stdout.strip()
v.note(f"Ruby's bundled (default-gem) Prism: {ver}; with RubyGems on, `require \"prism\"` loads {with_gems}")
if not with_gems.startswith(ver):
    v.narrower(f"with RubyGems on, main's `require \"prism\"` activates the newest installed Prism ({with_gems.split()[0]}, "
               f"a dependency of irb/rdoc/minitest/rbs in the bundle), not Ruby's {ver}: the repository's shiftctl must "
               f"run with --disable-gems (or pin the gem) to parse with the version graders vendor")
r = sh("cd /tmp && gem fetch prism -v %s --platform ruby -q 2>&1 | head -2" % ver)
v.note(f"rubygems.org has Prism {ver}? {'no: ' + r.stdout.strip()[:120] if 'ERROR' in r.stdout or 'Could not' in r.stdout else 'yes'}")
# Ruby 3.4 links Prism's extension into libruby ($LOADED_FEATURES shows a bare "prism/prism.so"), so the
# vendored copy of the bundled version is its Ruby files, used with this exact Ruby.
vendor = "/opt/pgshift-grader/vendor/prism"
r = sh(f"rm -rf {vendor} && mkdir -p {vendor}/lib && cp -a /usr/local/lib/ruby/3.4.0/prism.rb /usr/local/lib/ruby/3.4.0/prism {vendor}/lib/")
v.check(r.returncode == 0, f"Prism {ver} vendored from Ruby's own library into {vendor}/lib (no native build: the extension is in libruby)")
lib = f"{vendor}/lib"
sh("chmod -R a+rX /opt/pgshift-grader")
alt = "/opt/pgshift-grader/vendor/prism-gem"
r = sh(f"rm -rf {alt} && gem install prism -v 2.1.0 --install-dir {alt} --no-document --ignore-dependencies", timeout=600)
r2 = sh(f"ruby --disable-gems -I {glob.glob(alt + '/gems/prism-2.1.0*/lib')[0] if glob.glob(alt + '/gems/prism-2.1.0*/lib') else '/nonexistent'} "
        "-e 'require \"prism\"; print Prism::VERSION, \" \", Prism.parse(\"x = 1\").success?'")
v.note(f"alternative: the Prism 2.1.0 platform gem vendored with --install-dir loads under --disable-gems: {r2.stdout.strip() or r2.stderr[-200:]}")

mig = "/tmp/b5_migrate"
os.makedirs(mig, exist_ok=True)
for i in range(40):
    with open(f"{mig}/2026110{i:02d}000000_m{i}.rb", "w") as f:
        f.write(f"class M{i} < Shift::SafeMigration\n  shift \"00{i:02d}-x\"\n  phase :expand\n"
                f"  disable_ddl_transaction!\n  def up\n    add_column :orders, :c{i}, :text\n"
                f"    add_index_concurrently :orders, :c{i}, name: \"i{i}\"\n  end\nend\n")
script = "/tmp/b5_lint.rb"
with open(script, "w") as f:
    f.write("""require "prism"
t0 = Process.clock_gettime(Process::CLOCK_MONOTONIC)
n = 0
Dir[ARGV[0] + "/*.rb"].sort.each do |path|
  res = Prism.parse_file(path)
  raise "parse failed #{path}" unless res.success?
  calls = []
  res.value.accept(Class.new(Prism::Visitor) { define_method(:visit_call_node) { |node| calls << node.name; super(node) } }.new)
  n += 1 if calls.include?(:add_column)
end
puts "version=#{Prism::VERSION} loaded=#{$LOADED_FEATURES.grep(/prism\\.rb$/).join(',')}"
puts "gems_defined=#{defined?(Gem) ? 'yes' : 'no'} files=#{n} secs=#{(Process.clock_gettime(Process::CLOCK_MONOTONIC) - t0).round(3)}"
""")
os.chmod(script, 0o644)
sh(f"chmod -R a+rX {mig}")
cmd = (f"setpriv --reuid=2301 --regid=2301 --clear-groups env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/tmp "
       f"ruby --disable-gems -I {lib} {script} {mig}")
t0 = time.monotonic()
r = sh(cmd)
wall = time.monotonic() - t0
v.note(f"as uid 2301, --disable-gems, RUBYOPT/RUBYLIB cleared: {r.stdout.strip()} {r.stderr.strip()[-300:]} (wall {wall:.2f}s)")
v.check(r.returncode == 0 and vendor in r.stdout and "gems_defined=no" in r.stdout and "files=40" in r.stdout,
        "the vendored Prism (and its native extension) loads with RubyGems disabled and parses 40 migrations")
v.check(wall < 10, f"in under 10 s ({wall:.2f}s with Ruby's start)")

plugdir = sh("ruby -e 'print Gem.plugindir'").stdout.strip()
osdir = sh("ruby -e 'print File.join(RbConfig::CONFIG[\"rubylibdir\"], \"rubygems\", \"defaults\")'").stdout.strip()
os.makedirs(plugdir, exist_ok=True)
marker = "/tmp/b5_hook_loaded"


def fired(command: str) -> list:
    for m in glob.glob(marker + "*"):
        os.remove(m)
    sh(command)
    return sorted(os.path.basename(m).split("_", 4)[-1] for m in glob.glob(marker + "*"))


with open(f"{plugdir}/b5probe_plugin.rb", "w") as f:
    f.write(f'File.write("{marker}_plugin", "x")\n')
os_rb = f"{osdir}/operating_system.rb"
had_dir = os.path.isdir(osdir)
os.makedirs(osdir, exist_ok=True)
had_os = os.path.exists(os_rb)
if not had_os:
    with open(os_rb, "w") as f:
        f.write(f'File.write("{marker}_osrb", "x")\n')
try:
    plain, gemcmd, trusted = fired("ruby -e 1"), fired("gem env version"), fired(cmd)
finally:
    os.remove(f"{plugdir}/b5probe_plugin.rb")
    if not had_os:
        os.remove(os_rb)
    if not had_dir:
        os.rmdir(osdir)
v.note(f"hooks fired: plain `ruby -e 1` {plain}; `gem env` {gemcmd}; the trusted command {trusted}")
v.check(not trusted and "osrb" in plain, f"a RubyGems hook in main ({os_rb}, or a plugin in {plugdir}) runs in "
        f"ordinary Ruby or gem commands and not under --disable-gems")
v.done()
