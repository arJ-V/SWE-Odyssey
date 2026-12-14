#!/bin/bash
# B4 in the stack's main container (with the platform's seccomp profile): Python playwright and
# @playwright/test 1.65.2 want the same headless-shell build, and Node's launches it sandboxed as
# wdbrowser (uid 2402) from the shared PLAYWRIGHT_BROWSERS_PATH.
set -u
node_pw=/opt/workdock-grader/checkout/node_modules/.pnpm/playwright-core@1.65.2/node_modules/playwright-core
py_pw=$(/opt/atlas-grader/bin/python -c 'import playwright, os; print(os.path.join(os.path.dirname(playwright.__file__), "driver", "package"))')
rev() { node -e 'const b = require(process.argv[1] + "/browsers.json").browsers.find((x) => x.name === "chromium-headless-shell"); console.log(b.revision)' "$1"; }
node_rev=$(rev "$node_pw"); py_rev=$(rev "$py_pw")
echo "  headless shell build: @playwright/test $node_rev, Python playwright $py_rev; installed: $(ls "$PLAYWRIGHT_BROWSERS_PATH")"
home=$(mktemp -d /tmp/b4.XXXX) && chown 2402:2402 "$home"
out=$(setpriv --reuid=2402 --regid=2402 --clear-groups env HOME="$home" PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_BROWSERS_PATH" node -e '
const { chromium } = require(process.argv[1] + "/node_modules/@playwright/test");
(async () => {
  const browser = await chromium.launch({ chromiumSandbox: true });
  const page = await browser.newPage();
  await page.setContent("<p id=x>sandboxed</p>");
  console.log("page:", await page.textContent("#x"));
  const ps = require("child_process").execSync("ps -eo uid=,args=").toString().split("\n").filter((l) => (l.trim().split(/\s+/)[1] || "").endsWith("/chrome-headless-shell"));
  console.log("uids:", [...new Set(ps.map((l) => l.trim().split(/\s+/)[0]))].join(","), "no-sandbox:", ps.some((l) => l.includes("--no-sandbox")));
  await browser.close();
})().catch((e) => { console.log("launch failed:", e.message.split("\n")[0]); process.exit(1); });
' /opt/workdock-grader/checkout 2>&1)
code=$?
rm -rf "$home"
echo "$out" | sed 's/^/  /'
if [ "$node_rev" = "$py_rev" ] && [ $code = 0 ] && echo "$out" | grep -q "uids: 2402 no-sandbox: false"; then echo "B4: holds"; else echo "B4: DOES NOT HOLD"; exit 1; fi
