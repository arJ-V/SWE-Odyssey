/** A small test runner: `test(name, fn)`, then `runAll()`; a failure sets the exit status. */
type Fn = () => void | Promise<void>;
const tests: { name: string; fn: Fn }[] = [];

export function test(name: string, fn: Fn): void {
  tests.push({ name, fn });
}

export class AssertionFailed extends Error {}

export function ok(cond: unknown, message = "expected a true value"): void {
  if (!cond) throw new AssertionFailed(message);
}

export function equal<T>(got: T, want: T, message = ""): void {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g !== w) throw new AssertionFailed(`${message ? message + ": " : ""}got ${g}, want ${w}`);
}

/** Runs `fn` and returns what it threw (awaiting it if it is async); fails if it did not throw. */
export async function throwsAsync(fn: () => unknown): Promise<any> {
  try {
    await fn();
  } catch (e) {
    return e;
  }
  throw new AssertionFailed("expected an error");
}

export function throws(fn: () => unknown): any {
  try {
    fn();
  } catch (e) {
    return e;
  }
  throw new AssertionFailed("expected an error");
}

export async function runAll(): Promise<number> {
  const only = process.env.GKTOKEN_TEST;
  let failed = 0;
  let ran = 0;
  for (const t of tests) {
    if (only && !t.name.includes(only)) continue;
    ran++;
    try {
      await t.fn();
    } catch (e) {
      failed++;
      console.log(`FAIL ${t.name}\n  ${(e as Error).stack ?? e}`);
    }
  }
  console.log(`${ran - failed} passed, ${failed} failed`);
  return failed;
}
