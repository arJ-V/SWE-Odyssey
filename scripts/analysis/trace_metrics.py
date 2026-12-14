#!/usr/bin/env python3
"""Trace diagnostics for screening runs: what the agent did, step by step, from its trajectory.

    python3 scripts/analysis/trace_metrics.py JOBS_DIR [--segments segments.csv]
        [--config sequences/<seq>/testing/trace_metrics.yaml] [--sequences-root sequences]
        [--csv OUT.csv] [--md OUT.md]

    python3 scripts/analysis/trace_metrics.py --template SEQ   # skeleton config from the ticket docs

JOBS_DIR is a Harbor jobs directory from run_paired.py (or any directory above one): every
`<job>/<trial>/steps/<step>/agent/trajectory.json` under it is one row, a fresh trial's only step
or one step of the experienced session. `segments.csv` (from `odyssey account`) is used when given
or when one sits in JOBS_DIR; without it the reward, minutes, calls and tokens come from the
verifier files, result.json and the trajectory.

These are diagnostics for the screen report, not design targets. Columns:

- solved, minutes, new_tokens, calls: from segments.csv (`reward`, `agent_seconds`/60,
  `it_delta_net`, `n_llm_calls`); otherwise reward.json, the step's agent_execution times, the
  context-growth estimate and the number of model calls in the trajectory (`*_src` says which).
- first_read_s / first_edit_s / first_live_s: seconds from the ticket message to the first file
  read (`cat`/`sed -n`/`nl` or a read tool), the first edit of a file outside /tmp (a patch, an
  edit tool, `sed -i`, a redirect or `tee` into a file) and the first live command (the house CLI
  from sequence.toml `tool` with a subcommand, `psql`, `curl`, `grpcurl`, `go test`; config
  `live`). Times are those of the model call that issued the command.
- chars_read / chars_before_edit: characters of tool output returned to the model in the step,
  and in the calls before the one that made the first edit.
- repro_before_edit: 1 when a scenario-driving command (config `driving`: e.g. relaybox's
  `relayctl emit|clock advance|mock-receiver script|dispatch pause`) ran before the first edit,
  either directly or inside a script the agent wrote and then ran (config `driving_script`
  patterns matched against the script's text). Status-only commands never count.
- revisions: times a check (config `checks`: tests, gate, build, deploy) failed and the agent
  then edited again; a run of failures before one edit counts once. Failure = non-zero exit code,
  except 126/127 (command not found: an environment snag, not a finding). Codex steps use the
  ordered command and file-change events of agent/codex.txt; other agents the exit codes printed
  in the trajectory's tool output.
- compactions: segments.csv `compactions`, else context drops below 70% between model calls
  (`ctx_drops` is always the trajectory count).
- throttle_wait_s: sum of the server's "try again in X" / retry delays over the step's
  rate-limit events (429, "rate limit", "exceeded retry limit, last status: 429"); a lower bound.
  throttle_gap_s: upper bound from the timestamps (excess over the median gap of the largest
  gaps, one per retry burst), the heuristic of the screening runs' throttle.py. THROTTLE-TIMEOUT
  when the step hit the agent timeout and agent seconds minus the larger wait is under
  sequence.toml `agent_timeout_sec` (1800 by default).
- crux_touched / possible_bypass: with a per-ticket touchpoints list (config `tickets`), whether
  the step's segment.patch touched every group of the intended crux (a group is touched when a
  changed path matches one of its `files` globs or a changed line matches one of its `patterns`).
  possible_bypass = 1 when the step passed without touching it. Read the diff before calling it
  a bypass: an alternative design can be legitimate.

Config: `sequences/<seq>/testing/trace_metrics.yaml` is read when present (or --config). Keys:
`live_subcommands`, `live`, `driving`, `driving_script`, `checks`, `ticket_marker`, `tickets`.
See sequences/relaybox/testing/trace_metrics.yaml. PyYAML is used when installed; otherwise a
small built-in reader handles the block-style subset that file uses.

The Markdown summary has per-ticket medians over fresh runs and the experienced step against
the fresh median. Tests: scripts/analysis/test_trace_metrics.py.
"""

from __future__ import annotations

import argparse
import ast
import collections
import csv
import fnmatch
import glob
import json
import os
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT = 1800.0
TICKET_MARKER = r"You will work through|This is ticket \d+ of \d+"

# Command position: start of the text or after a separator, optional env assignments and a
# wrapper (timeout N, time, env, sudo), optional path prefix (bin/, ./, /app/bin/).
CMD_POS = (r"(?:^|[;&|(\n`]|\$\()\s*(?:\w+=\S*\s+)*(?:(?:timeout\s+\S+|time|env|sudo|exec|nohup)\s+)*"
           r"(?:[\w./${}-]*/)?")
READ_CMD = re.compile(r"(?:^|(?<=[\s;&|(]))(cat\s+(?!>)(?:[\w./{]|[\"'](?!\$))|sed -n|nl\s)")
WRITE_TARGET = re.compile(
    r"(?:cat\s*>>?|tee\s+(?:-a\s+)?|(?<![0-9&])>>?)\s*[\"']?(?P<path>[\w./${}-]+)")
INPLACE = re.compile(r"\b(sed\s+-i|perl\s+-p?i)\b")
# Scratch paths: not repository edits. A path under a shell variable counts as scratch unless the
# variable names the repository (agents keep smoke scripts in $smoke_dir, $tmp, mktemp dirs ...).
SCRATCH = re.compile(r"^[\"']?(/tmp/|/var/tmp/|/dev/|/proc/|&|\$(?!\{?(?:PWD|REPO\w*|ROOT|APP\w*|WORKDIR)\b))", re.I)
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\s*\1\b", re.S)
SCRIPT_RUN = re.compile(r"(?:go\s+run|python3?|bash|sh|node|ruby|perl)\s+[\"']?(?P<path>[\w./${}-]+\.(?:go|py|sh|js|rb|pl))")
EXIT_CODE = re.compile(r"(?:\"exit_code\"\s*:\s*|exit(?:ed)?(?: with)? (?:code|status)[:\s]+|\[exit code:\s*|"
                       r"Process exited with code\s+)(-?\d+)", re.I)
RATE = re.compile(r"429|rate.?limit|too many requests", re.I)
TRY_AGAIN = re.compile(r"try again in ((?:\d+h)?(?:\d+m(?!s))?[\d.]+(?:ms|s))")
RETRY_MS = re.compile(r"retry_?delay_?ms\"?\s*[:=]\s*(\d+)", re.I)
RETRY_IN = re.compile(r"retr(?:y|ying)\s+(?:in|after)\s+([\d.]+)\s*(ms|s|sec|secs|seconds)\b", re.I)


# ----------------------------------------------------------------------------------- config

def _scalar(text: str):
    text = text.strip()
    if not text:
        return None
    if text[0] in "\"'":
        if text[0] == '"':
            return json.loads(text)
        return text[1:-1].replace("''", "'")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_scalar(x) for x in _split_flow(inner)] if inner else []
    if text in ("true", "false"):
        return text == "true"
    if text in ("null", "~"):
        return None
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return text


def _split_flow(text: str) -> list[str]:
    out, cur, quote = [], "", None
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote, cur = ch, cur + ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x for x in out if x.strip()]


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def mini_yaml(text: str):
    """Block mappings and lists, quoted or plain scalars, flow lists. Enough for the config."""
    lines = [(len(l) - len(l.lstrip(" ")), l.strip()) for l in map(_strip_comment, text.splitlines()) if l.strip()]
    pos = 0

    def block(indent: int):
        nonlocal pos
        if pos >= len(lines):
            return None
        if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
            items = []
            while pos < len(lines) and lines[pos][0] == indent and (lines[pos][1].startswith("- ") or lines[pos][1] == "-"):
                rest = lines[pos][1][1:].strip()
                if not rest:
                    pos += 1
                    items.append(block(lines[pos][0]) if pos < len(lines) and lines[pos][0] > indent else None)
                elif re.match(r"^[\w.-]+:(\s|$)", rest) and not rest.startswith(("'", '"')):
                    # a mapping item: re-read its first line as a key at indent + 2
                    lines[pos] = (indent + 2, rest)
                    items.append(block(indent + 2))
                else:
                    items.append(_scalar(rest))
                    pos += 1
            return items
        mapping = {}
        while pos < len(lines) and lines[pos][0] == indent and not lines[pos][1].startswith("- "):
            m = re.match(r"^(\"[^\"]*\"|'[^']*'|[^:]+):(?:\s+(.*))?$", lines[pos][1])
            if not m:
                raise ValueError(f"cannot read config line: {lines[pos][1]!r}")
            key = _scalar(m.group(1))
            pos += 1
            if m.group(2) not in (None, ""):
                mapping[key] = _scalar(m.group(2))
            elif pos < len(lines) and (lines[pos][0] > indent or (lines[pos][0] == indent and lines[pos][1].startswith("- "))):
                mapping[key] = block(lines[pos][0])
            else:
                mapping[key] = None
        return mapping

    return block(lines[0][0]) if lines else {}


def load_yaml(path: Path):
    text = path.read_text()
    try:
        import yaml  # type: ignore
    except ImportError:
        return mini_yaml(text)
    return yaml.safe_load(text)


def load_toml(path: Path) -> dict:
    text = path.read_text()
    try:
        import tomllib  # type: ignore
        return tomllib.loads(text)
    except ImportError:
        pass
    seq = {}
    section = None
    for line in text.splitlines():
        m = re.match(r"^\[(\w+)\]\s*$", line.strip())
        if m:
            section = m.group(1)
            continue
        m = re.match(r"^(\w+)\s*=\s*(\"[^\"]*\"|[\d.]+)", line.strip())
        if m and section == "sequence":
            seq[m.group(1)] = _scalar(m.group(2))
    return {"sequence": seq}


class SeqConfig:
    """Command patterns and touchpoints for one sequence."""

    def __init__(self, name: str, sequences_root: Path, config_path: Path | None = None):
        self.name = name
        toml_path = sequences_root / name / "sequence.toml"
        seq = load_toml(toml_path).get("sequence", {}) if toml_path.is_file() else {}
        self.tool = seq.get("tool") or ""
        self.timeout = float(seq.get("agent_timeout_sec") or DEFAULT_TIMEOUT)
        path = config_path or sequences_root / name / "testing" / "trace_metrics.yaml"
        self.config_path = path if path.is_file() else None
        cfg = (load_yaml(path) or {}) if self.config_path else {}
        tool = re.escape(self.tool) if self.tool else None

        subs = cfg.get("live_subcommands")
        if tool:
            sub = (r"(?:" + "|".join(re.escape(s) for s in subs) + r")(?![/\w.-])") if subs else r"(?!-|help\b)[a-z][\w-]*"
            live = [CMD_POS + tool + r"\s+" + sub]
        else:
            live = []
        live += [CMD_POS + r"(?:psql|curl|grpcurl)\s", CMD_POS + r"go\s+test\b"]
        live += [self.expand(p) for p in cfg.get("live") or []]
        self.live = [re.compile(p) for p in live]

        driving = cfg.get("driving")
        if driving is None:
            driving = [CMD_POS + tool + r"\s+(?:emit|send|publish|inject|trigger|advance|simulate|replay|load)\b"] if tool else []
        self.driving = [re.compile(self.expand(p)) for p in driving]
        self.driving_script = [re.compile(self.expand(p)) for p in (cfg.get("driving_script") or [])] + self.driving

        checks = cfg.get("checks")
        if checks is None:
            checks = [CMD_POS + r"go\s+(?:test|build|vet)\b", CMD_POS + r"(?:python3?\s+-m\s+)?(?:pytest|tox|make)\b",
                      # a test, deploy, build or check script: python3 deploy/deploy.py, bash scripts/test.sh
                      CMD_POS + r"(?:python3?|bash|sh|node)\s+[\w./-]*(?:test|deploy|build|verify|gate|check)[\w.-]*\.(?:py|sh|js)\b",
                      CMD_POS + r"(?:npm|pnpm|yarn)\s+(?:test|run\s+(?:build|test|lint))\b",
                      CMD_POS + r"cargo\s+(?:test|build|check)\b"]
            if tool:
                checks.append(CMD_POS + tool + r"\s+(?:verify|deploy|lint|proto-lint|check|test|build|gate|gen)\b")
        self.checks = [re.compile(self.expand(p)) for p in checks]
        self.ticket_marker = re.compile(cfg.get("ticket_marker") or TICKET_MARKER)
        self.tickets = {str(k).upper(): v for k, v in (cfg.get("tickets") or {}).items()}

    def expand(self, pattern: str) -> str:
        """Config patterns may use {cmd} (command position) and {tool} (the house CLI)."""
        return pattern.replace("{cmd}", CMD_POS).replace("{tool}", re.escape(self.tool) if self.tool else "(?!)")

    @staticmethod
    def any(patterns, text: str) -> bool:
        return any(p.search(text) for p in patterns)


# ------------------------------------------------------------------------------- trajectory

def ts(value: str) -> float:
    value = value.replace("Z", "+00:00")
    m = re.match(r"^(.*?\.\d{1,6})\d*(\+.*)?$", value)
    if m:
        value = m.group(1) + (m.group(2) or "")
    return datetime.fromisoformat(value).timestamp()


def msg_text(step: dict) -> str:
    m = step.get("message") or ""
    if isinstance(m, list):
        m = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in m)
    return m if isinstance(m, str) else json.dumps(m)


def obs_text(step: dict) -> str:
    out = []
    for r in (step.get("observation") or {}).get("results") or []:
        c = r.get("content")
        if isinstance(c, str) and c.startswith("[{"):
            try:
                c = "".join(x.get("text", "") for x in ast.literal_eval(c))
            except Exception:
                pass
        if isinstance(c, list):
            c = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in c)
        if not isinstance(c, str):
            c = json.dumps(c)
        if c.count("\\n") > c.count("\n"):
            c = c.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')
        out.append(c)
    return "".join(out)


def _patch_files(text: str) -> list[tuple[str, str]]:
    return re.findall(r"\*\*\* (Add|Update|Delete) File: ([^\n\"\\]+)", text)


def _patch_adds(text: str) -> dict[str, str]:
    """Contents of files a codex patch adds (for scripts the agent writes and later runs)."""
    out = {}
    for m in re.finditer(r"\*\*\* Add File: ([^\n\"\\]+)\n(.*?)(?=\n\*\*\* |\Z)", text, re.S):
        out[m.group(1).strip()] = "\n".join(l[1:] for l in m.group(2).splitlines() if l.startswith("+"))
    return out


def tool_events(tc: dict) -> list[dict]:
    """Normalise one tool call to [{kind, text, paths, content}]; kind in cmd/edit/read/search/other."""
    name = tc.get("function_name") or ""
    low = name.lower()
    a = tc.get("arguments") or {}
    if not isinstance(a, dict):
        a = {"input": str(a)}
    if low in ("wait", "write_stdin"):
        return [{"kind": "other", "text": json.dumps(a)[:200]}]
    if low in ("exec_command", "shell", "bash", "run_shell", "run_command", "terminal", "execute") or \
            "shell" in low or "bash" in low:
        cmd = a.get("cmd") or a.get("command") or a.get("script") or ""
        if isinstance(cmd, list):
            cmd = " ".join(cmd)
        if "*** Begin Patch" in cmd:
            return [{"kind": "edit", "text": cmd, "paths": [f for _, f in _patch_files(cmd)], "content": _patch_adds(cmd)}]
        return [{"kind": "cmd", "text": cmd}]
    if low == "apply_patch":
        txt = a.get("input") or a.get("patch") or json.dumps(a)
        return [{"kind": "edit", "text": txt, "paths": [f for _, f in _patch_files(txt)], "content": _patch_adds(txt)}]
    if low == "exec":  # codex code mode: a JS program calling tools.*
        return codex_exec_events(a.get("input", "") or json.dumps(a))
    path = a.get("file_path") or a.get("path") or a.get("filename") or a.get("notebook_path") or ""
    if re.search(r"todo|goal|task|plan|memory|agent", low):
        return [{"kind": "other", "text": f"{name} {json.dumps(a)[:200]}"}]
    if any(k in low for k in ("write", "edit", "replace", "patch", "create", "insert")):
        content = a.get("content") or a.get("new_string") or a.get("new_str") or ""
        return [{"kind": "edit", "text": f"{name} {path}", "paths": [path] if path else [],
                 "content": {path: content} if path and isinstance(content, str) else {}}]
    if any(k in low for k in ("read", "view", "open", "cat")):
        return [{"kind": "read", "text": f"{name} {path}", "paths": [path] if path else []}]
    if any(k in low for k in ("grep", "glob", "search", "find", "list", "ls")):
        return [{"kind": "search", "text": f"{name} {json.dumps(a)[:200]}"}]
    return [{"kind": "other", "text": f"{name} {json.dumps(a)[:200]}"}]


def codex_exec_events(src: str) -> list[dict]:
    res = []
    ms = list(re.finditer(r"tools\.(exec_command|apply_patch|write_stdin)\(", src))
    for i, m in enumerate(ms):
        kind = m.group(1)
        arg = src[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(src)]
        if kind == "exec_command" and re.match(r"\{\s*cmd\s*[,}]", arg):
            # cmd comes from a JS array of command strings: take every literal that looks like one
            for lit in re.findall(r'"((?:[^"\\]|\\.)*)"', src):
                try:
                    lit = json.loads('"' + lit + '"')
                except Exception:
                    pass
                if re.search(r"\b(cat|sed|rg|grep|psql|go |git |ls |head|curl|python3?)\b|/", lit) and len(lit) > 8 \
                        and " " in lit:
                    res.append({"kind": "cmd", "text": lit})
            continue
        if kind == "exec_command":
            mm = re.search(r"cmd\s*:\s*(\"(?:[^\"\\]|\\.)*\"|`(?:[^`\\]|\\.)*`|'(?:[^'\\]|\\.)*')", arg, re.S)
            cmd = mm.group(1) if mm else arg[:300]
            if cmd.startswith('"'):
                try:
                    cmd = json.loads(cmd)
                except Exception:
                    pass
            elif cmd.startswith(("`", "'")):
                cmd = cmd[1:-1]
            res.append({"kind": "cmd", "text": cmd})
        elif kind == "apply_patch":
            body = arg
            if body.lstrip().startswith('"'):
                try:
                    body = json.loads(re.match(r'\s*("(?:[^"\\]|\\.)*")', body).group(1))
                except Exception:
                    pass
            res.append({"kind": "edit", "text": body[:300], "paths": [f for _, f in _patch_files(body)],
                        "content": _patch_adds(body)})
        else:
            res.append({"kind": "other", "text": arg[:80]})
    if not res and "apply_patch" in src:
        res.append({"kind": "edit", "text": src[:300], "paths": [f for _, f in _patch_files(src)], "content": _patch_adds(src)})
    if not res:
        res.append({"kind": "other", "text": src[:200]})
    return res


def cmd_writes(cmd: str) -> list[str]:
    """Repository files a shell command writes (redirects, tee, sed -i), scratch paths left out."""
    body = HEREDOC.sub("", cmd)
    paths = [m.group("path") for m in WRITE_TARGET.finditer(body)]
    paths = [p for p in paths if p and not SCRATCH.match(p) and not p.startswith("-") and p != "&1" and
             (re.search(r"\.\w+$", p) or "/" in p) and not re.match(r"^\d", p)]
    for m in INPLACE.finditer(body):
        segment = re.split(r"&&|\|\||[;|\n]", body[m.end():], maxsplit=1)[0]
        segment = re.sub(r"'[^']*'", " ", segment)  # drop the quoted sed/perl program
        targets = [t.strip("\"'") for t in segment.split() if not t.startswith("-") and ("/" in t or re.search(r"\.\w+[\"']?$", t))]
        if not targets or any(not SCRATCH.match(t) for t in targets):
            paths.append(targets[0] if targets else "<in-place>")
    return paths


def heredoc_scripts(cmd: str) -> dict[str, str]:
    """Files written by `cat > PATH <<EOF ... EOF` in a command."""
    out = {}
    for m in re.finditer(r"cat\s*>\s*[\"']?([\w./${}-]+)[\"']?\s*<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\s*\2\b", cmd, re.S):
        out[m.group(1)] = m.group(3)
    return out


def ctx_size(step: dict) -> int | None:
    m = step.get("metrics")
    if not m:
        return None
    extra = m.get("extra") or {}
    if "total_tokens" in extra:
        return int(extra["total_tokens"])
    return int(m.get("prompt_tokens") or 0) + int(m.get("completion_tokens") or 0)


def segment_bounds(steps: list[dict], cfg: SeqConfig, started_at: float | None) -> int:
    starts = [i for i, s in enumerate(steps) if s.get("source") == "user" and cfg.ticket_marker.search(msg_text(s))]
    if starts:
        return starts[-1]
    if started_at is not None:
        for i, s in enumerate(steps):
            if s.get("timestamp") and ts(s["timestamp"]) >= started_at - 1:
                return i
    users = [i for i, s in enumerate(steps) if s.get("source") == "user"]
    return users[0] if users else 0


def analyse_trajectory(path: Path, cfg: SeqConfig, started_at: float | None) -> dict:
    d = json.load(open(path))
    steps = d.get("steps") or []
    start = segment_bounds(steps, cfg, started_at)
    seg = steps[start:]
    prev_ctx = None
    for s in steps[:start][::-1]:
        prev_ctx = ctx_size(s)
        if prev_ctx is not None:
            break
    t0 = ts(seg[0]["timestamp"]) if seg else 0.0
    t_end = ts(seg[-1]["timestamp"]) if seg else 0.0
    ctxs = [c for c in (ctx_size(s) for s in seg) if c is not None]
    drops = sum(1 for a, b in zip(ctxs, ctxs[1:]) if b < a * 0.7)
    markers = sum(1 for s in seg if re.search(r"compact_boundary|context_compacted|session is being continued from a previous",
                                               json.dumps(s.get("extra") or {}) + msg_text(s)[:300]))

    events = []  # ordered: {t, step, kind, text, tags}
    written: dict[str, str] = {}
    chars_by_step = []  # (step index, chars)
    for si, s in enumerate(seg):
        tcs = s.get("tool_calls") or []
        if not tcs:
            continue
        t = ts(s["timestamp"]) - t0
        out = obs_text(s)
        chars_by_step.append((si, len(out)))
        for tc in tcs:
            for ev in tool_events(tc):
                ev.update(t=t, step=si, obs=out)
                text = ev["text"]
                tags = set()
                if ev["kind"] == "edit":
                    written.update(ev.get("content") or {})
                    if any(not SCRATCH.match(p) for p in ev.get("paths") or ["<tool>"]):
                        tags.add("edit")
                elif ev["kind"] == "read":
                    tags.add("read")
                elif ev["kind"] == "cmd":
                    scripts = heredoc_scripts(text)
                    written.update(scripts)
                    bare = HEREDOC.sub("", text)
                    if cmd_writes(text):
                        tags.add("edit")
                    if READ_CMD.search(bare):
                        tags.add("read")
                    if cfg.any(cfg.live, bare):
                        tags.add("live")
                    if cfg.any(cfg.checks, bare):
                        tags.add("check")
                    if cfg.any(cfg.driving, bare):
                        tags.add("drive")
                    for m in SCRIPT_RUN.finditer(bare):
                        body = _lookup(written, m.group("path"))
                        if body is not None and cfg.any(cfg.driving_script, body):
                            tags.add("drive")
                    # an inline program fed on stdin (python3 - <<EOF) that drives the system
                    for hm in HEREDOC.finditer(text):
                        before = text[:hm.start()]
                        if re.search(r"(?:python3?|node|bash|sh|go\s+run)\s+-?\s*$", before.splitlines()[-1] if before.splitlines() else "") \
                                and cfg.any(cfg.driving_script, hm.group(2)):
                            tags.add("drive")
                ev["tags"] = tags
                events.append(ev)

    def first(tag):
        for i, e in enumerate(events):
            if tag in e["tags"]:
                return i
        return None

    i_edit = first("edit")
    edit_step = events[i_edit]["step"] if i_edit is not None else None
    drive_before = [e for e in events[: i_edit if i_edit is not None else len(events)] if "drive" in e["tags"]]
    out = {
        "start_ts": t0,
        "traj_minutes": round((t_end - t0) / 60, 2),
        "traj_calls": sum(1 for s in seg if s.get("metrics")),
        "end_ctx": ctxs[-1] if ctxs else None,
        "first_ctx": ctxs[0] if ctxs else None,
        "prev_ctx": prev_ctx,
        "ctx_drops": drops,
        "compaction_markers": markers,
        "chars_read": sum(n for _, n in chars_by_step),
        "chars_before_edit": sum(n for si, n in chars_by_step if edit_step is None or si < edit_step),
        "events": events,
        "drive_cmds": [e["text"] for e in drive_before],
        "first_drive_s": next((round(e["t"]) for e in events if "drive" in e["tags"]), None),
        "gaps": [ts(b["timestamp"]) - ts(a["timestamp"]) for a, b in zip(seg, seg[1:])
                 if a.get("tool_calls") and b.get("source") == "agent"],
    }
    for tag in ("read", "edit", "live"):
        i = first(tag)
        out[f"first_{tag}_s"] = round(events[i]["t"]) if i is not None else None
    out["repro_before_edit"] = 1 if drive_before else 0
    return out


def _lookup(written: dict[str, str], path: str) -> str | None:
    if path in written:
        return written[path]
    base = os.path.basename(path)
    for k, v in written.items():
        if os.path.basename(k) == base:
            return v
    return None


# -------------------------------------------------------------------------------- revisions

def is_failure(code) -> bool:
    return code is not None and int(code) != 0 and int(code) not in (126, 127)


def revisions_codex(codex_txt: Path, cfg: SeqConfig) -> int | None:
    seq = []  # ("fail"|"edit"|"pass")
    for line in open(codex_txt, errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        it = e.get("item") or {}
        if e.get("type") != "item.completed":
            continue
        if it.get("type") == "file_change":
            if any(not SCRATCH.match(c.get("path", "")) for c in it.get("changes") or [{}]):
                seq.append("edit")
        elif it.get("type") == "command_execution":
            cmd = it.get("command") or ""
            m = re.match(r"^/bin/(?:ba)?sh -l?c (.*)$", cmd, re.S)
            if m:
                cmd = m.group(1)
                if cmd[:1] in "'\"":
                    cmd = cmd[1:-1].replace("'\\''", "'")
            bare = HEREDOC.sub("", cmd)
            if cmd_writes(cmd):
                seq.append("edit")
            if cfg.any(cfg.checks, bare):
                seq.append("fail" if is_failure(it.get("exit_code")) else "pass")
    return count_revisions(seq)


def revisions_trajectory(events: list[dict], cfg: SeqConfig) -> int:
    seq = []
    for e in events:
        if "edit" in e["tags"]:
            seq.append("edit")
        if "check" in e["tags"]:
            codes = [int(c) for c in EXIT_CODE.findall(e["obs"])]
            seq.append("fail" if any(is_failure(c) for c in codes) else "pass")
    return count_revisions(seq)


def count_revisions(seq: list[str]) -> int:
    """Failed check -> later edit transitions. Failures before the first edit (a status probe that
    happens to include `verify`, the base tree's own findings) are not revisions."""
    n, pending, edited = 0, False, False
    for x in seq:
        if x == "edit":
            edited = True
        if x == "fail" and edited:
            pending = True
        elif x == "edit" and pending:
            n += 1
            pending = False
    return n


# --------------------------------------------------------------------------------- throttle

def _secs(text: str) -> float:
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(h|ms|m|s)", text):
        total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
    return total


def throttle(agent_dir: Path, traj_gaps: list[float]) -> dict:
    waits, events, bursts = 0.0, 0, 0
    logs = [p for p in agent_dir.iterdir() if p.is_file() and p.name != "trajectory.json" and
            p.suffix in (".txt", ".log", ".jsonl", ".json")] if agent_dir.is_dir() else []
    for p in logs:
        for line in open(p, errors="replace"):
            if not RATE.search(line):
                continue
            # codex: rate-limit retries are "error" events; skip echoes inside tool output
            if p.name == "codex.txt":
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") != "error":
                    continue
                line = e.get("message", "")
                if not RATE.search(line):
                    continue
            elif len(line) > 4000:
                continue
            events += 1
            m = TRY_AGAIN.search(line)
            if m:
                waits += _secs(m.group(1))
            elif RETRY_MS.search(line):
                waits += int(RETRY_MS.search(line).group(1)) / 1000
            elif RETRY_IN.search(line):
                n, unit = RETRY_IN.search(line).groups()
                waits += float(n) / (1000 if unit == "ms" else 1)
            a = re.search(r"Reconnecting\.\.\. (\d+)/", line) or re.search(r"attempt\D{0,3}(\d+)", line, re.I)
            if a is None or a.group(1) == "1":
                bursts += 1
    gaps = traj_gaps
    rollouts = sorted(glob.glob(str(agent_dir / "sessions" / "**" / "*.jsonl"), recursive=True))
    if rollouts and events:
        gaps, last_in = [], None
        for l in open(rollouts[-1], errors="replace"):
            try:
                e = json.loads(l)
            except ValueError:
                continue
            p = e.get("payload") or {}
            if e.get("type") != "response_item":
                continue
            kind = p.get("type")
            if kind in ("function_call_output", "custom_tool_call_output") or (kind == "message" and p.get("role") == "user"):
                last_in = ts(e["timestamp"])
            elif kind in ("reasoning", "message", "function_call", "custom_tool_call") and last_in is not None:
                gaps.append(ts(e["timestamp"]) - last_in)
                last_in = None
    gap_wait = 0.0
    if events and gaps:
        med = statistics.median(gaps)
        excess = sorted((g - med for g in gaps), reverse=True)[:max(bursts, 1)]
        gap_wait = sum(x for x in excess if x > 0)
    return {"rate_limit_events": events, "throttle_wait_s": round(waits, 1), "throttle_gap_s": round(gap_wait, 1)}


# -------------------------------------------------------------------------------- crux audit

def parse_diff(text: str) -> tuple[set[str], list[str]]:
    files, lines = set(), []
    for line in text.splitlines():
        m = re.match(r"^diff --git a/(\S+) b/(\S+)", line)
        if m:
            files.update(m.groups())
            continue
        m = re.match(r"^(?:\+\+\+|---) (?:[ab]/)?(\S+)", line)
        if m:
            if m.group(1) != "/dev/null":
                files.add(m.group(1))
            continue
        if line.startswith(("+", "-")):
            lines.append(line[1:])
    return files, lines


def crux_audit(patch: Path | None, spec: dict | None) -> dict:
    if not spec:
        return {"crux_touched": "", "crux_missing": "", "patch_files": ""}
    if patch is None or not patch.is_file():
        return {"crux_touched": "no-patch", "crux_missing": "", "patch_files": ""}
    files, lines = parse_diff(patch.read_text(errors="replace"))
    groups = spec.get("touchpoints") or []
    missing = []
    for g in groups:
        hit = any(fnmatch.fnmatchcase(f, glob_) for f in files for glob_ in g.get("files") or [])
        if not hit:
            pats = [re.compile(p) for p in g.get("patterns") or []]
            hit = any(p.search(l) for p in pats for l in lines)
        if not hit:
            missing.append(g.get("name") or "/".join((g.get("files") or []) + (g.get("patterns") or [])))
    return {"crux_touched": "0" if missing else "1", "crux_missing": "; ".join(missing), "patch_files": len(files)}


# ------------------------------------------------------------------------------------ rows

def load_segments(paths: list[Path]) -> dict:
    out = {}
    for p in paths:
        with open(p, newline="") as fh:
            for r in csv.DictReader(fh):
                out[(r.get("job", ""), r.get("trial", ""), r.get("step_name", ""))] = r
                out.setdefault((r.get("job", ""), "", r.get("step_name", "")), r)
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def step_result(trial: Path, step: str) -> dict:
    res_path = trial / "result.json"
    if not res_path.is_file():
        return {}
    try:
        res = json.load(open(res_path))
    except ValueError:
        return {}
    for sr in res.get("step_results") or []:
        if sr.get("step_name") == step:
            return sr
    return {}


def run_label(job: str, trial: str) -> tuple[str, str]:
    arm = "exp" if re.search(r"(^|[-_])exp($|[-_])", job) or "__exp__" in trial or trial.endswith("__exp") else \
        ("fresh" if "fresh" in job or "fresh" in trial else "")
    m = re.search(r"-(p\d+)-", job + "-")
    run = m.group(1) if m else job
    return arm, run


def build_rows(root: Path, segments: dict, sequences_root: Path, config: Path | None) -> list[dict]:
    configs: dict[str, SeqConfig] = {}
    rows = []
    for traj in sorted(root.rglob("trajectory.json")):
        if traj.parent.name != "agent" or traj.parent.parent.parent.name != "steps":
            continue
        step_dir = traj.parent.parent
        trial_dir = step_dir.parent.parent
        job_dir = trial_dir.parent
        step, trial, job = step_dir.name, trial_dir.name, job_dir.name
        seg = segments.get((job, trial, step)) or segments.get((job, "", step)) or {}
        sequence = seg.get("sequence") or trial.split("__")[0]
        if sequence not in configs:
            configs[sequence] = SeqConfig(sequence, sequences_root, config)
        cfg = configs[sequence]
        ticket = (seg.get("ticket") or (step.split("-", 1)[1] if "-" in step else step)).upper()
        arm, run = run_label(job, trial)
        sr = step_result(trial_dir, step)
        ex = sr.get("agent_execution") or {}
        started = ts(ex["started_at"]) if ex.get("started_at") else None
        a = analyse_trajectory(traj, cfg, started)

        # outcome and effort
        reward, reward_src = _num(seg.get("reward")), "csv"
        if reward is None:
            reward_src = "verifier"
            rj = step_dir / "verifier" / "reward.json"
            if rj.is_file():
                reward = _num(json.load(open(rj)).get("reward"))
            elif (sr.get("verifier_result") or {}).get("rewards"):
                reward = _num(sr["verifier_result"]["rewards"].get("reward"))
        agent_s = _num(seg.get("agent_seconds"))
        if agent_s is None and ex.get("started_at") and ex.get("finished_at"):
            agent_s = ts(ex["finished_at"]) - ts(ex["started_at"])
        minutes = round(agent_s / 60, 2) if agent_s is not None else a["traj_minutes"]
        tokens, tok_src = _num(seg.get("it_delta_net")), "csv"
        if tokens is None and a["end_ctx"] is not None:
            tok_src = "ctx-estimate"
            tokens = a["end_ctx"] - (a["prev_ctx"] if a["prev_ctx"] else (a["first_ctx"] or 0))
        calls = _num(seg.get("n_llm_calls"))
        if calls is None:
            calls = a["traj_calls"]
        compactions = _num(seg.get("compactions"))
        if compactions is None:
            compactions = max(a["ctx_drops"], a["compaction_markers"])

        codex_txt = step_dir / "agent" / "codex.txt"
        revisions = revisions_codex(codex_txt, cfg) if codex_txt.is_file() else revisions_trajectory(a["events"], cfg)

        thr = throttle(step_dir / "agent", a["gaps"])
        exc = seg.get("exception") or ((sr.get("exception_info") or {}).get("exception_type") or "")
        timed_out = "timeout" in exc.lower() or (agent_s is not None and agent_s >= cfg.timeout - 10)
        wait = max(thr["throttle_wait_s"], thr["throttle_gap_s"])
        status = "THROTTLE-TIMEOUT" if timed_out and thr["rate_limit_events"] and agent_s is not None and \
            agent_s - wait < cfg.timeout else ("timeout" if timed_out else "")

        patch = next((p for p in (step_dir / "artifacts" / "segment.patch", step_dir / "verifier" / "segment.patch")
                      if p.is_file()), None)
        audit = crux_audit(patch, cfg.tickets.get(ticket))
        bypass = "" if reward != 1 or audit["crux_touched"] not in ("0", "1") else ("1" if audit["crux_touched"] == "0" else "0")

        rows.append({
            "sequence": sequence, "ticket": ticket, "arm": arm, "run": run, "job": job, "trial": trial, "step": step,
            "solved": "" if reward is None else int(reward == 1), "solved_src": reward_src,
            "minutes": minutes, "new_tokens": "" if tokens is None else int(tokens), "new_tokens_src": tok_src,
            "calls": int(calls),
            "first_read_s": a["first_read_s"], "first_edit_s": a["first_edit_s"], "first_live_s": a["first_live_s"],
            "chars_read": a["chars_read"], "chars_before_edit": a["chars_before_edit"],
            "repro_before_edit": a["repro_before_edit"], "first_drive_s": a["first_drive_s"],
            "drive_cmds_before_edit": " || ".join(re.sub(r"\s+", " ", c)[:120] for c in a["drive_cmds"][:3]),
            "revisions": revisions,
            "compactions": int(compactions), "ctx_drops": a["ctx_drops"],
            "rate_limit_events": thr["rate_limit_events"], "throttle_wait_s": thr["throttle_wait_s"],
            "throttle_gap_s": thr["throttle_gap_s"], "agent_seconds": "" if agent_s is None else round(agent_s, 1),
            "exception": exc, "throttle_status": status,
            "crux_touched": audit["crux_touched"], "crux_missing": audit["crux_missing"], "possible_bypass": bypass,
        })
    return rows


# --------------------------------------------------------------------------------- summary

def _med(values):
    vals = [float(v) for v in values if v not in ("", None)]
    return statistics.median(vals) if vals else None


def _fmt(v, nd=0, k=False):
    if v is None:
        return "–"
    if k:
        return f"{v / 1000:.0f}k"
    return f"{v:.{nd}f}"


def summary_md(rows: list[dict], title: str) -> str:
    out = [f"# Trace metrics: {title}", "",
           "Diagnostics, not design targets. Fresh columns are medians over fresh runs; "
           "`repro` counts steps that drove a scenario before their first edit; `bypass` counts passing "
           "steps whose diff missed the crux touchpoints (read the diff before calling it one).", ""]
    tickets = sorted({(r["sequence"], r["ticket"]) for r in rows})
    out += ["## Fresh runs, per ticket (medians)", "",
            "| Ticket | Solved | Min | New tokens | Calls | First read / edit / live s | Chars read | Before edit | "
            "Repro | Revisions | Compactions | Throttle s (max) | Bypass |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for seq, t in tickets:
        fr = [r for r in rows if r["ticket"] == t and r["sequence"] == seq and r["arm"] != "exp"]
        if not fr:
            continue
        solved = [r for r in fr if r["solved"] == 1]
        thr = max(max(float(r["throttle_wait_s"]), float(r["throttle_gap_s"])) for r in fr)
        byp = [r for r in fr if r["possible_bypass"] == "1"]
        audited = [r for r in fr if r["possible_bypass"] in ("0", "1")]
        out.append(
            f"| {t} | {len(solved)}/{len(fr)} | {_fmt(_med(r['minutes'] for r in fr), 2)} | "
            f"{_fmt(_med(r['new_tokens'] for r in fr), k=True)} | {_fmt(_med(r['calls'] for r in fr))} | "
            f"{_fmt(_med(r['first_read_s'] for r in fr))} / {_fmt(_med(r['first_edit_s'] for r in fr))} / "
            f"{_fmt(_med(r['first_live_s'] for r in fr))} | {_fmt(_med(r['chars_read'] for r in fr), k=True)} | "
            f"{_fmt(_med(r['chars_before_edit'] for r in fr), k=True)} | "
            f"{sum(r['repro_before_edit'] for r in fr)}/{len(fr)} | {_fmt(_med(r['revisions'] for r in fr), 1)} | "
            f"{sum(r['compactions'] for r in fr)} | {thr:.0f} | "
            f"{f'{len(byp)}/{len(audited)}' if audited else '–'} |")
    exp = [r for r in rows if r["arm"] == "exp"]
    if exp:
        out += ["", "## Experienced vs fresh", "",
                "Ratio = fresh median / experienced (above 1: the experienced step used less).", "",
                "| Ticket | Exp solved | Exp min | Fresh min | New tokens exp / fresh (ratio) | Calls exp / fresh | "
                "First edit s exp / fresh | Chars read exp / fresh (ratio) | Exp repro | Exp revisions | Exp compactions | "
                "Exp throttle s |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in sorted(exp, key=lambda r: (r["sequence"], r["step"])):
            fr = [x for x in rows if x["ticket"] == r["ticket"] and x["sequence"] == r["sequence"] and x["arm"] != "exp"]
            ft, fc = _med(x["new_tokens"] for x in fr), _med(x["chars_read"] for x in fr)
            et = _num(r["new_tokens"])
            ratio = lambda f, e: f"{f / e:.2f}" if f and e else "–"
            out.append(
                f"| {r['ticket']} | {r['solved']} | {_fmt(_num(r['minutes']), 2)} | {_fmt(_med(x['minutes'] for x in fr), 2)} | "
                f"{_fmt(et, k=True)} / {_fmt(ft, k=True)} ({ratio(ft, et)}) | {r['calls']} / {_fmt(_med(x['calls'] for x in fr))} | "
                f"{_fmt(_num(r['first_edit_s']))} / {_fmt(_med(x['first_edit_s'] for x in fr))} | "
                f"{_fmt(r['chars_read'], k=True)} / {_fmt(fc, k=True)} ({ratio(fc, r['chars_read'])}) | "
                f"{r['repro_before_edit']} | {r['revisions']} | {r['compactions']} | "
                f"{max(float(r['throttle_wait_s']), float(r['throttle_gap_s'])):.0f} |")
    out += ["", "## Flags", ""]
    n = len(rows)
    out.append(f"- Repro before first edit: {sum(r['repro_before_edit'] for r in rows)}/{n} steps.")
    for r in rows:
        if r["repro_before_edit"]:
            out.append(f"  - {r['job']} {r['step']}: `{r['drive_cmds_before_edit'][:160]}`")
    byp = [r for r in rows if r["possible_bypass"] == "1"]
    audited = [r for r in rows if r["possible_bypass"] in ("0", "1")]
    out.append(f"- Possible crux bypass (passed without touching the touchpoints): {len(byp)}/{len(audited)} audited passing steps.")
    for r in byp:
        out.append(f"  - {r['ticket']} {r['arm']} {r['run']}: missing {r['crux_missing']}")
    tt = [r for r in rows if r["throttle_status"]]
    out.append(f"- Timeouts: {len(tt)} ({sum(1 for r in tt if r['throttle_status'] == 'THROTTLE-TIMEOUT')} THROTTLE-TIMEOUT).")
    for r in tt:
        out.append(f"  - {r['job']} {r['step']}: {r['throttle_status']} (agent {r['agent_seconds']} s, "
                   f"wait {r['throttle_wait_s']}-{r['throttle_gap_s']} s)")
    thr = [r for r in rows if r["rate_limit_events"]]
    out.append(f"- Rate-limited steps: {len(thr)}/{n}; largest wait estimate "
               f"{max([max(float(r['throttle_wait_s']), float(r['throttle_gap_s'])) for r in thr] or [0]):.0f} s.")
    return "\n".join(out) + "\n"


# -------------------------------------------------------------------------------- template

def template(sequence: str) -> str:
    """Skeleton config from docs/design/<seq>/tickets/*.md: each ticket's `Touches:` paths."""
    lines = [f"# trace_metrics.py config for {sequence} (skeleton from docs/design/{sequence}/tickets).",
             "# Fill in each ticket's crux and keep only the touchpoints the intended crux requires.",
             "tickets:"]
    for md in sorted((ROOT / "docs" / "design" / sequence / "tickets").glob("*.md")):
        text = md.read_text()
        m = re.search(r"^- Touches:(.*?)(?=^\S|^- \w+:|\Z)", text, re.S | re.M)
        paths = re.findall(r"`([^`]+)`", m.group(1)) if m else []
        lines += [f"  {md.stem}:", '    crux: "TODO"', "    touchpoints:", "      - name: TODO",
                  "        files: [" + ", ".join(json.dumps(p if "/" in p else f"**{p}*") for p in paths) + "]",
                  "        patterns: []"]
    return "\n".join(lines) + "\n"


def write_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("jobs", nargs="?", type=Path)
    ap.add_argument("--segments", type=Path, action="append", default=None)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--sequences-root", type=Path, default=ROOT / "sequences")
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--template", metavar="SEQ")
    args = ap.parse_args(argv)
    if args.template:
        sys.stdout.write(template(args.template))
        return 0
    if not args.jobs:
        ap.error("JOBS_DIR is required")
    seg_paths = args.segments if args.segments is not None else \
        [p for p in (args.jobs / "segments.csv",) if p.is_file()]
    rows = build_rows(args.jobs, load_segments(seg_paths), args.sequences_root, args.config)
    if not rows:
        print(f"no steps/*/agent/trajectory.json under {args.jobs}", file=sys.stderr)
        return 1
    csv_path = args.csv or args.jobs / "trace_metrics.csv"
    md_path = args.md or csv_path.with_suffix(".md")
    write_csv(rows, csv_path)
    md_path.write_text(summary_md(rows, str(args.jobs.name)))
    print(f"{len(rows)} steps -> {csv_path}, {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
