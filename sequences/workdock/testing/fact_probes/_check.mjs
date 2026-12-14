// Shared by the Node fact probes: collect observations, exit 0 when every check held.
export function checks(fact) {
  let failed = 0;
  return {
    check(ok, what) {
      console.log(`  ${ok ? "ok  " : "FAIL"} ${what}`);
      if (!ok) failed++;
    },
    done() {
      console.log(`${fact}: ${failed ? `DOES NOT HOLD (${failed} check(s) failed)` : "holds"}`);
      process.exit(failed ? 1 : 0);
    },
  };
}
