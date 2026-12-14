#!/bin/bash
# cdcbridge P11-P14, P16 (run in main as root; main has 4 CPUs). Prints key=value lines.
set -uo pipefail
export JAVA_HOME=/opt/java/openjdk GRADLE_USER_HOME=/opt/gradle-home PATH=/opt/java/openjdk/bin:/opt/gradle/gradle-8.12.1/bin:/usr/bin:/bin
W=/tmp/kt; rm -rf $W /tmp/trusted; cp -a /opt/kt-base $W; cd $W
ms() { echo $(( ($(date +%s%N) - $1) / 1000000 )); }
timed() { local k=$1; shift; local s=$(date +%s%N); "$@" > /tmp/kt-$k.log 2>&1; local rc=$?; echo "$k=$(ms $s)ms rc=$rc"; [ $rc = 0 ] || tail -15 /tmp/kt-$k.log; }
APPLY=$(ls modules/apply/src/main/kotlin/com/fernbrook/cdc/apply/Part*.kt | head -1)
# P13: first build after setup (daemon start, configuration, the base build cache), one module edited
echo "fun probeEdit1(): Int = 1" >> $APPLY
timed p13_first_build_after_setup gradle -q installDist
echo "fun probeEdit2(): Int = 2" >> $APPLY
timed p13_incremental_apply_warm_daemon gradle -q installDist
timed p13_apply_test gradle -q :apply:test
timed p13_full_test gradle -q test --rerun-tasks
CORE=$(ls modules/core/src/main/kotlin/com/fernbrook/cdc/core/Part*.kt | head -1)
echo "fun probeEdit3(): Int = 3" >> $CORE
timed p13_incremental_core_warm_daemon gradle -q installDist
# P12: a same-size, same-mtime change to a source file
P=modules/cli/src/main/kotlin/com/fernbrook/cdc/cli/Probe.kt
cp -p $P /tmp/probe.orig
sed 's/AAAA/BBBB/' /tmp/probe.orig > $P && touch -r /tmp/probe.orig $P
echo "p12_sizes $(stat -c %s /tmp/probe.orig) $(stat -c %s $P) mtimes $(stat -c %Y /tmp/probe.orig) $(stat -c %Y $P)"
gradle -q :cli:installDist >/dev/null 2>&1; echo "p12_warm_daemon_project_gradle_kept: $(modules/cli/build/install/cli/bin/cli)"
sed 's/AAAA/CCCC/' /tmp/probe.orig > $P && touch -r /tmp/probe.orig $P
gradle --stop >/dev/null 2>&1
gradle -q :cli:installDist >/dev/null 2>&1; echo "p12_new_daemon_project_gradle_kept: $(modules/cli/build/install/cli/bin/cli)"
sed 's/AAAA/DDDD/' /tmp/probe.orig > $P && touch -r /tmp/probe.orig $P
gradle --stop >/dev/null 2>&1; rm -rf .gradle
gradle -q :cli:installDist >/dev/null 2>&1; echo "p12_project_gradle_removed: $(modules/cli/build/install/cli/bin/cli)"
# P11: a new dependency under the offline init script
sed -i 's#^dependencies {#dependencies {\n    implementation("com.google.guava:guava:33.3.1-jre")#' modules/dq/build.gradle.kts
gradle -q :dq:compileKotlin > /tmp/kt-p11.log 2>&1; echo "p11_new_dependency rc=$?"; grep -m3 -E "offline|Could not resolve|locked|lock" /tmp/kt-p11.log
git -C $W checkout -q -- . 2>/dev/null || sed -i '/guava/d' modules/dq/build.gradle.kts
gradle --stop >/dev/null 2>&1
# P13: the grader's trusted build (no daemon, no configuration cache, seeded copy of the cache) as cdcbuild
s=$(date +%s%N); mkdir -p /tmp/trusted && cp -a /opt/kt-base /tmp/trusted/src && cp -a /opt/gradle-home /tmp/trusted/gh && mkdir -p /tmp/trusted/home && chown -R cdcbuild /tmp/trusted
echo "p13_trusted_seed_copy=$(ms $s)ms gradle_home=$(du -sh /opt/gradle-home | cut -f1)"
s=$(date +%s%N); runuser -u cdcbuild -- env -i JAVA_HOME=/opt/java/openjdk GRADLE_USER_HOME=/tmp/trusted/gh HOME=/tmp/trusted/home \
  PATH=/opt/java/openjdk/bin:/usr/bin:/bin JAVA_TOOL_OPTIONS= JDK_JAVA_OPTIONS= _JAVA_OPTIONS= GRADLE_OPTS= JAVA_OPTS= \
  bash -c 'cd /tmp/trusted/src && /opt/gradle/gradle-8.12.1/bin/gradle --offline --no-daemon --no-configuration-cache --no-scan -q :app:installDist :cli:installDist' > /tmp/kt-trusted.log 2>&1
echo "p13_trusted_build=$(ms $s)ms rc=$?"; tail -5 /tmp/kt-trusted.log
# P14: JVM start of the cli, 20 calls, without and with AppCDS
CLI=$W/modules/cli/build/install/cli
CP=$(ls $CLI/lib/*.jar | tr '\n' ':')
s=$(date +%s%N); for i in $(seq 20); do java -cp $CP com.fernbrook.cdc.cli.MainKt >/dev/null; done; echo "p14_cli_start_avg=$(( $(ms $s) / 20 ))ms (no CDS)"
java -XX:ArchiveClassesAtExit=/tmp/cli.jsa -cp $CP com.fernbrook.cdc.cli.MainKt >/dev/null 2>&1
s=$(date +%s%N); for i in $(seq 20); do java -XX:SharedArchiveFile=/tmp/cli.jsa -cp $CP com.fernbrook.cdc.cli.MainKt >/dev/null; done; echo "p14_cli_start_avg=$(( $(ms $s) / 20 ))ms (AppCDS)"
# P16: login shells
echo "p16_root: $(bash -lc 'command -v java gradle | tr "\n" " "; java -version 2>&1 | head -1')"
echo "p16_nobody: $(runuser -u nobody -- bash -lc 'command -v java gradle | tr "\n" " "' 2>&1)"
