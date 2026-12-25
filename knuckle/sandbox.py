"""Runs a program that nobody has read yet: no network, no home folder, no other design, only the folders it is given.

Uses bubblewrap (`bwrap`, in every Linux distribution; the same thing Flatpak uses). Design programs are written by an agent, so without
bubblewrap they do not run at all, unless the person at the keyboard says so with KNUCKLE_SANDBOX=off.
"""
from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
ETC = ("ld.so.cache", "ld.so.conf", "ld.so.conf.d", "alternatives", "fonts", "java-21-openjdk", "java-25-openjdk", "openmpi", "magic", "mime.types", "localtime")


class SandboxError(RuntimeError):
    pass


@dataclass
class Done:
    code: int
    out: str
    seconds: float
    timed_out: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out and not self.cancelled


def status() -> dict:
    """Can programs run here, and shut in or not?"""
    if os.environ.get("KNUCKLE_SANDBOX", "").lower() == "off":
        return {"ok": True, "shut_in": False, "note": "KNUCKLE_SANDBOX=off: design programs run with all your rights"}
    b = shutil.which("bwrap")
    if not b:
        return {"ok": False, "shut_in": False, "note": "bubblewrap is not installed, so design programs do not run. Debian and Ubuntu: apt install bubblewrap"}
    global _works
    if _works is None:
        r = subprocess.run([b, *_base(), "true"], capture_output=True, text=True, timeout=20)
        _works = "" if r.returncode == 0 else (r.stderr.strip() or "it does not start")[-300:]
    return {"ok": not _works, "shut_in": not _works, "note": f"bubblewrap does not work here: {_works}" if _works else "bubblewrap"}


_works: str | None = None


def _base() -> list[str]:
    a = ["--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--hostname", "knuckle", "--ro-bind", "/usr", "/usr"]
    for d in ("bin", "sbin", "lib", "lib64"):
        p = Path("/" + d)
        if p.is_symlink():
            a += ["--symlink", os.readlink(p), str(p)]
        elif p.is_dir():
            a += ["--ro-bind", str(p), str(p)]
    a += ["--dir", "/etc"]
    for f in ETC:
        a += ["--ro-bind-try", f"/etc/{f}", f"/etc/{f}"]
    return a + ["--ro-bind-try", "/opt", "/opt", "--proc", "/proc", "--dev", "/dev", "--dir", "/nest"]


def _python_dirs() -> list[str]:
    """Where this Python and its packages live. uv keeps its Pythons in the home folder, which the program otherwise cannot see."""
    out = []
    for p in (sys.prefix, sys.base_prefix, *(str(Path(x)) for x in sys.path if x.endswith("site-packages"))):
        q = str(Path(p).resolve())
        for d in {p, q}:
            if d not in ("/", "/usr") and not d.startswith("/usr/") and os.path.isdir(d) and d not in out:
                out.append(d)
    return out


def _limits(mem_gb: float, cpu_s: int):
    def f():
        for what, n in ((resource.RLIMIT_AS, int(mem_gb * 2 ** 30)), (resource.RLIMIT_CPU, cpu_s), (resource.RLIMIT_FSIZE, 2 * 2 ** 30), (resource.RLIMIT_CORE, 0)):
            soft, hard = resource.getrlimit(what)
            n = n if hard == resource.RLIM_INFINITY else min(n, hard)
            resource.setrlimit(what, (n, n))
        os.nice(5)
    return f


def run(cmd: list[str], *, ro: dict[str | Path, str] | None = None, rw: dict[str | Path, str] | None = None, cwd: str = "/tmp",
        env: dict[str, str] | None = None, timeout: float = 600, mem_gb: float = 12, stdin: str | None = None,
        on_line: Callable[[str], None] | None = None, cancel: threading.Event | None = None, keep: int = 400_000) -> Done:
    """Run cmd shut in. `ro` and `rw` map a folder or file here to where the program sees it. Everything it prints comes back in `out`, the last `keep` characters."""
    st = status()
    if not st["ok"]:
        raise SandboxError(st["note"])
    ro, rw = {str(k): v for k, v in (ro or {}).items()}, {str(k): v for k, v in (rw or {}).items()}
    scratch = tempfile.mkdtemp(prefix="knuckle-", dir=os.environ.get("TMPDIR") or None)
    env = {"PATH": f"{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin", "HOME": "/nest", "USER": "knuckle", "LANG": "C.UTF-8", "TMPDIR": "/tmp",
           "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "MPLCONFIGDIR": "/tmp/mpl", **(env or {})}
    passwd = Path(scratch) / ".passwd"
    passwd.write_text(f"knuckle:x:{os.getuid()}:{os.getgid()}:knuckle:/nest:/bin/sh\n")
    if st["shut_in"]:
        a = [shutil.which("bwrap"), *_base(), "--ro-bind", str(passwd), "/etc/passwd", "--bind", scratch, "/tmp"]
        for d in _python_dirs():
            a += ["--ro-bind", d, d]
        for sub in ("knuckle", "library", "core/target"):
            a += ["--ro-bind-try", str(ROOT / sub), str(ROOT / sub)]
        for d in filter(None, os.environ.get("KNUCKLE_SANDBOX_BIND", "").split(":")):       # tools installed in odd places
            a += ["--ro-bind-try", d, d]
        for k, v in ro.items():
            a += ["--ro-bind", k, v]
        for k, v in rw.items():
            a += ["--bind", k, v]
        for k, v in env.items():
            a += ["--setenv", k, v]
        full, kw = [*a, "--chdir", cwd, "--", *cmd], {}
    else:                                                                                    # the person asked for it: same call, real paths
        back = {**{v: k for k, v in ro.items()}, **{v: k for k, v in rw.items()}, "/tmp": scratch}
        fix = lambda s: next((back[v] + s[len(v):] for v in sorted(back, key=len, reverse=True) if s == v or s.startswith(v + "/")), s)
        full, kw = [fix(c) for c in cmd], dict(cwd=fix(cwd), env={k: fix(v) for k, v in env.items()})
        full = ["env", f"KNUCKLE_PATHS={':'.join(f'{k}={v}' for k, v in back.items())}", *full]
    t0, tail, total = time.time(), [], 0
    proc = subprocess.Popen(full, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", start_new_session=True, preexec_fn=_limits(mem_gb, int(timeout * 8) + 60), **kw)
    state = {"timed_out": False, "cancelled": False}
    over = threading.Event()

    def watch():
        while not over.wait(0.3):
            state["timed_out"] = time.time() - t0 > timeout
            state["cancelled"] = cancel is not None and cancel.is_set()
            if state["timed_out"] or state["cancelled"]:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                return
    threading.Thread(target=watch, daemon=True).start()
    try:
        if stdin is not None:
            threading.Thread(target=lambda: (proc.stdin.write(stdin), proc.stdin.close()), daemon=True).start()
        for line in proc.stdout:
            tail.append(line)
            total += len(line)
            while total > keep and len(tail) > 1:
                total -= len(tail.pop(0))
            if on_line:
                on_line(line.rstrip("\n"))
        proc.wait()
    finally:
        over.set()
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)
    return Done(proc.returncode, "".join(tail), round(time.time() - t0, 3), **state)
