"""Helpers for the stress, print and guide stages (stress/print/assembly guide). Nothing here registers a stage."""
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

# gmsh keeps one global model per process and the build engine runs stages in threads: every gmsh session takes this lock.
GMSH_LOCK = threading.RLock()


def tmpdir(sub: str = "make") -> Path:
    """A fresh scratch folder under $TMPDIR (never /tmp: it is a small RAM disk on this machine).  The caller removes it."""
    base = Path(os.environ.get("TMPDIR") or Path(__file__).resolve().parents[4] / ".cache/tmp")
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=sub + "-", dir=base))


@contextmanager
def scratch(sub: str = "make"):
    import shutil
    p = tmpdir(sub)
    try:
        yield p
    finally:
        shutil.rmtree(p, ignore_errors=True)
