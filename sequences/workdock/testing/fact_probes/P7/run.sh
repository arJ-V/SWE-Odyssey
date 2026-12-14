#!/bin/bash
# P7: TypeScript 5.9 with module/moduleResolution NodeNext: a relative import needs its .js
# extension and a JSON import needs `with { type: "json" }`; with both it compiles and runs.
# Run from an installed copy of the repository (node_modules/.bin/tsc).
set -u
tsc="$PWD/node_modules/.bin/tsc"
work=$(mktemp -d)
cd "$work"
printf '{"type": "module"}\n' > package.json
printf '{"compilerOptions": {"module": "NodeNext", "moduleResolution": "NodeNext", "target": "ES2023", "strict": true, "resolveJsonModule": true, "outDir": "out", "skipLibCheck": true}, "include": ["*.ts"]}\n' > tsconfig.json
printf '{"name": "probe"}\n' > data.json
printf 'export const x = 1;\n' > lib.ts
failed=0
check() { if [ "$1" = 0 ]; then echo "  ok   $2"; else echo "  FAIL $2"; failed=$((failed+1)); fi; }

printf 'import { x } from "./lib";\nconsole.log(x);\n' > main.ts
out=$("$tsc" -p . 2>&1); echo "$out" | grep -q "TS2835" ; check $? "extensionless relative import refused: $(echo "$out" | grep -o 'TS2835[^.]*' | head -1)"

printf 'import { x } from "./lib.js";\nimport data from "./data.json";\nconsole.log(x, data.name);\n' > main.ts
out=$("$tsc" -p . 2>&1); echo "$out" | grep -q "TS1543" ; check $? "JSON import without an attribute refused: $(echo "$out" | grep -o 'TS1543[^.]*' | head -1)"

printf 'import { x } from "./lib.js";\nimport data from "./data.json" with { type: "json" };\nconsole.log(x, data.name);\n' > main.ts
out=$("$tsc" -p . 2>&1); check $? "with .js and the attribute it compiles ${out}"
run=$(node out/main.js 2>&1); [ "$run" = "1 probe" ]; check $? "and runs: $run"
cd / && rm -rf "$work"
if [ $failed = 0 ]; then echo "P7: holds"; else echo "P7: DOES NOT HOLD ($failed check(s) failed)"; exit 1; fi
