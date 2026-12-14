# Shared by the probe scripts: run cases in throwaway containers of the probe image, as root (the
# agent's power over main), no network, 4 CPUs and 6 GB each (sequence.toml's trial size), up to
# $JOBS at once; each case's output goes to $OUT/<case>.out.
IMAGE=${IMAGE:-gk-probe}
JOBS=${JOBS:-6}
GRADE="python3 -I /opt/probe/gk_build.py grade"
PWNED='echo "PWNED: $(sort -u /tmp/pwned 2>/dev/null | tr "\n" ";")"'

case_run() {  # case_run <name> <bash script>
    docker run --rm --network none --cpus 4 --memory 6g -v "$HERE:/probes:ro" \
        --label gk-probe=1 "$IMAGE" bash -c "$2" > "$OUT/$1.out" 2>&1
}

case_bg() {  # like case_run, at most $JOBS at once
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
    case_run "$@" &
}

summary() {  # summary <case>...: one line per case from the grade JSON and the PWNED line
    python3 - "$OUT" "$@" <<'PY'
import json, sys, os
out = sys.argv[1]
for case in sys.argv[2:]:
    text = open(os.path.join(out, case + ".out")).read() if os.path.exists(os.path.join(out, case + ".out")) else ""
    res = next((json.loads(l) for l in text.splitlines() if l.startswith("{\"step\"")), None)
    pwned = next((l[7:] for l in text.splitlines() if l.startswith("PWNED: ")), "?").strip() or "-"
    if res is None:
        print(f"  {case:28} NO RESULT: {text.strip()[-300:]}")
        continue
    if "refused" in res:
        what = f"refused: {res['refused']} {res.get('why', '')}"[:110]
    else:
        what = f"build={res['build']} compiled={res['n_compiled']}"
        if res.get("errors"):
            what += " err=" + res["errors"][0][:70]
        if res.get("binary_markers"):
            what += f" binary has {res['binary_markers']}"
        if res.get("not_copied"):
            what += f" not-copied={res['not_copied']}"
        what += f" c6[written]={len(res.get('c6_as-written', []))} c6[proposed]={len(res.get('c6_proposed', []))}"
    print(f"  {case:28} {what} | pwned: {pwned}")
PY
}
