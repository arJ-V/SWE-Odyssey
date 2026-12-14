"""Run one command as an unprivileged account: the graders' privilege drop, on both platforms.

Shipped to /tests/atlas/ beside compose_grader.py or atlas_grader.py (so Harbor uploads it after
the agent's turn) and started by the grader's own interpreter, `python -I -S -B odyssey_drop.py
...`. It uses nothing else from main: no setpriv or any other program on PATH while it is root,
no /etc/passwd or /etc/group (the ids are the numbers it is given), no environment variable. It

  1. refuses when /etc/ld.so.preload exists (every program in main would load what it names);
  2. with --own-arg PREFIX, hands the directory named by the command's PREFIX<path> argument to
     the account (the profile Playwright made for the browser), without following symlinks;
  3. drops to the numeric uid and gid: no supplementary groups; real, effective, saved and
     filesystem ids all the account's; empties the inheritable capabilities and sets
     no_new_privs, so no setuid or file-capability program the command runs gives anything back;
  4. checks the result as the kernel reports it (getresuid/getresgid/getgroups and
     /proc/self/status): every id as asked, no group, every capability set empty, NoNewPrivs 1.
     Anything else, and it refuses;
  5. with --log PATH, opens PATH as the account (not following a symlink) for stdout and stderr;
  6. reports on the status channel: with --handshake STATUS_FD GO_FD it writes "ready" and waits
     for the parent's "go" (the parent checks /proc/<pid>/status of this process meanwhile);
     with --status-file PATH (opened while still root) it appends "ready <pid>" and goes on;
  7. execs the command, found on its environment's PATH: whatever it runs, runs as the account.

    python -I -S -B odyssey_drop.py --uid N --gid N (--handshake STATUS_FD GO_FD | --status-file PATH)
        [--own-arg PREFIX] [--log PATH] [--clean-env] [--setenv KEY=VALUE ...] -- command [arg ...]

Exit status 126 when it refuses (the reason on stderr and on the status channel), 127 when the
command cannot be run. compose_grader and atlas_grader import proc_status, credential_problems
and preload_problem from here for their own checks.
"""

import ctypes
import os
import stat
import sys

PRELOAD = "/etc/ld.so.preload"
CAPABILITY_SETS = ("CapInh", "CapPrm", "CapEff", "CapAmb")
PR_SET_NO_NEW_PRIVS = 38
_LINUX_CAPABILITY_VERSION_3 = 0x20080522


class Refused(Exception):
    pass


def proc_status(pid="self") -> dict:
    """/proc/<pid>/status as a dict of its fields."""
    values = {}
    with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as handle:
        for line in handle:
            key, sep, value = line.partition(":")
            if sep:
                values[key] = value.strip()
    return values


def credential_problems(status: dict, uid: int, gid: int) -> list:
    """What is wrong, in a /proc/<pid>/status, with a process that must run as uid:gid with
    nothing more: every uid and gid as asked, no supplementary group, no capability in any set,
    and no_new_privs set. Empty when it is right; a missing field is a problem."""
    problems = []
    for key, want in (("Uid", uid), ("Gid", gid)):
        if status.get(key, "").split() != [str(want)] * 4:
            problems.append(f"{key} {status.get(key, 'missing')!r} (want {want} four times)")
    if status.get("Groups", "missing").split():
        problems.append(f"supplementary groups {status.get('Groups', 'missing')!r}")
    for key in CAPABILITY_SETS:
        try:
            empty = int(status.get(key, "missing"), 16) == 0
        except ValueError:
            empty = False
        if not empty:
            problems.append(f"{key} {status.get(key, 'missing')}")
    if status.get("NoNewPrivs") != "1":
        problems.append(f"NoNewPrivs {status.get('NoNewPrivs', 'missing')}")
    return problems


def preload_problem() -> str:
    """Why main is not fit to run anything for the grader, as far as /etc/ld.so.preload goes:
    '' when it does not exist (main never needs one; the platform's guard moves one aside when a
    verifier starts)."""
    try:
        os.lstat(PRELOAD)
    except FileNotFoundError:
        return ""
    except OSError as exc:
        return f"{PRELOAD}: {exc.strerror}"
    return f"{PRELOAD} exists: every program in main would load the library it names"


def _own_tree(top: str, uid: int, gid: int) -> None:
    """Give a directory tree made by a root process (Playwright's profile) to uid:gid."""
    info = os.lstat(top)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0:
        raise Refused(f"{top} is not a directory of root's")
    os.lchown(top, uid, gid)
    for root, dirs, files in os.walk(top, followlinks=False):
        for name in dirs + files:
            os.lchown(os.path.join(root, name), uid, gid)


def _drop(uid: int, gid: int) -> None:
    if uid <= 0 or gid <= 0:
        raise Refused(f"uid {uid} / gid {gid}: never root")
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.capset.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    libc.prctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong)
    # setresuid() emptied the permitted, effective and ambient sets; this empties the inheritable one.
    header = (ctypes.c_uint32 * 2)(_LINUX_CAPABILITY_VERSION_3, 0)
    if libc.capset(header, (ctypes.c_uint32 * 6)()) != 0:
        raise Refused(f"capset: {os.strerror(ctypes.get_errno())}")
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise Refused(f"prctl(PR_SET_NO_NEW_PRIVS): {os.strerror(ctypes.get_errno())}")
    problems = credential_problems(proc_status(), uid, gid)
    if os.getresuid() != (uid, uid, uid) or os.getresgid() != (gid, gid, gid) or os.getgroups():
        problems.append(f"ids {os.getresuid()} {os.getresgid()} groups {os.getgroups()}")
    if problems:
        raise Refused("after the drop: " + "; ".join(problems))


def _parse(argv: list) -> dict:
    options = {"uid": None, "gid": None, "handshake": None, "status_file": None, "own_arg": None, "log": None,
               "clean_env": False, "setenv": []}
    i = 0
    while i < len(argv) and argv[i] != "--":
        flag = argv[i]
        if flag in ("--uid", "--gid"):
            options[flag[2:]] = int(argv[i + 1])
            i += 2
        elif flag == "--handshake":
            options["handshake"] = (int(argv[i + 1]), int(argv[i + 2]))
            i += 3
        elif flag in ("--status-file", "--own-arg", "--log", "--setenv"):
            key = flag[2:].replace("-", "_")
            if key == "setenv":
                options["setenv"].append(argv[i + 1])
            else:
                options[key] = argv[i + 1]
            i += 2
        elif flag == "--clean-env":
            options["clean_env"] = True
            i += 1
        else:
            raise Refused(f"unknown option {flag}")
    options["command"] = argv[i + 1:]
    if options["uid"] is None or options["gid"] is None or not options["command"]:
        raise Refused("--uid, --gid and a command are required")
    if (options["handshake"] is None) == (options["status_file"] is None):
        raise Refused("one of --handshake or --status-file is required")
    return options


def main(argv: list) -> None:
    status_fd = go_fd = None
    try:
        options = _parse(argv)
        if options["handshake"]:
            status_fd, go_fd = options["handshake"]
        else:
            status_fd = os.open(options["status_file"], os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC)
        problem = preload_problem()
        if problem:
            raise Refused(problem)
        uid, gid, command = options["uid"], options["gid"], options["command"]
        if options["own_arg"]:
            for arg in command[1:]:
                if arg.startswith(options["own_arg"]):
                    _own_tree(arg[len(options["own_arg"]):], uid, gid)
        _drop(uid, gid)
        env = {} if options["clean_env"] else dict(os.environ)
        for item in options["setenv"]:
            key, _, value = item.partition("=")
            env[key] = value
        if options["log"]:
            log = os.open(options["log"], os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            os.dup2(log, 1)
            os.dup2(log, 2)
            os.close(log)
    except (Refused, OSError, ValueError, IndexError) as exc:
        reason = f"refused: {exc}"
        sys.stderr.write(f"odyssey_drop: {reason}\n")
        if status_fd is not None:
            try:
                os.write(status_fd, (reason.replace("\n", " ") + "\n").encode())
            except OSError:
                pass
        os._exit(126)
    if go_fd is not None:
        os.write(status_fd, b"ready\n")
        if os.read(go_fd, 2) != b"go":
            os._exit(126)     # the parent refused what it saw
        os.close(go_fd)
    else:
        os.write(status_fd, f"ready {os.getpid()}\n".encode())
    os.close(status_fd)
    try:
        os.execvpe(command[0], command, env)
    except OSError as exc:
        sys.stderr.write(f"odyssey_drop: cannot run {command[0]}: {exc.strerror}\n")
        os._exit(127)


if __name__ == "__main__":
    main(sys.argv[1:])
