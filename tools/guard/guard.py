#!/usr/bin/env python3
"""Stops secrets and personal details from reaching a commit or a push. Standard library only.

    guard.py staged        what is about to be committed (pre-commit)
    guard.py message FILE  a commit message (commit-msg)
    guard.py push          the commits about to be pushed, read from git on stdin (pre-push)
    guard.py all           every file and every commit reachable from HEAD (CI, or by hand)

Two layers. gitleaks looks for keys and tokens. This file looks for personal details: generic patterns below, plus an
optional private list of terms that lives OUTSIDE the repository. Point to it with
`git config knuckle.privateTerms ~/.config/private-terms.txt` (one regular expression per line, several files separated
by ':'). If that setting exists and a file cannot be read, the guard blocks: a missing list must not look like a clean result.
Binary files, archives (zip, 3mf, fmu) and base64 data inside pages are searched too.
"""
import base64
import io
import os
import re
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip() or ".")
ZERO = re.compile(r"^0+$")
MAX_KB = 4096
AUTHOR_OK = re.compile(r"@users\.noreply\.github\.com$|^noreply@(github|anthropic)\.com$")

# One commit reached GitHub with a personal author address before the account setting was fixed. It is public already, the owner knows.
KNOWN = {"6f316ab530583f606d9f4b8d3125560b3d5ea462"}

# Files that must never be committed, whatever they contain.
PATHS = [
    (r"(^|/)PROJECT_MEMORY\.md$|(^|/)CLAUDE\.md$|(^|/)docs/workflows/", "private working notes"),
    (r"(^|/)\.env($|\.)|\.(pem|key|p12|pfx|jks|keystore|kdbx)$|(^|/)id_(rsa|ed25519|ecdsa)", "key or credential file"),
    (r"(^|/)(\.tools|\.cache|build|node_modules|\.venv|\.claude)/", "local or generated folder"),
    (r"(^|/)(vendor|datasheets?)/|(^|/)servo_(case|horns)\.", "third-party model or data sheet without a licence to republish"),
    (r"\.(xls|xlsx|doc|docx|dwg)$", "office or vendor file, publish the numbers instead"),
]
# Views have a folder called build of their own.
PATHS_OK = re.compile(r"^studio/src/views/build/")
# Personal details, in any file. (name, pattern)
TEXT = [
    ("home folder path", rb"/(?:home|Users)/(?!runner\b|user\b|you\b|USER\b)[A-Za-z0-9._-]+|[A-Za-z]:\\+Users\\+(?!Public)[A-Za-z0-9._-]+"),
    ("private scratch path", rb"/var/tmp/claude\b"),
    ("private network name", rb"\b[a-z0-9-]+\.ts\.net\b"),
    ("private IP address", rb"(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ("hardware address", rb"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])"),
    ("e-mail address", rb"[A-Za-z0-9._%+-]+@(?:gmail|googlemail|outlook|hotmail|live|icloud|me|proton|protonmail|yahoo)\.[a-z]{2,4}\b"),
    ("session link or id", rb"claude\.ai/code/(?!artifact)|\b(?:session|cse)_0[A-Za-z0-9]{16,}|\bcmsg_0[A-Za-z0-9]{16,}"),
    ("photo location", rb"GPSLatitude|GPSInfo|<exif:GPS"),
    ("private key", rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
TEXT = [(n, re.compile(p)) for n, p in TEXT]
# Files where personal-detail patterns are expected: the patterns themselves, and font authors' own copyright lines.
SKIP_TEXT = re.compile(r"^tools/guard/|^\.gitleaks\.toml$")
FONT_LICENCE = re.compile(r"(^|/)licen[cs]es?/[^/]+\.txt$")


def git(*a, **k):
    return subprocess.run(["git", *a], capture_output=True, cwd=ROOT, **k)


def private_terms():
    files = git("config", "--get", "knuckle.privateTerms").stdout.decode().strip()
    out = []
    for f in filter(None, files.split(":")):
        try:
            lines = Path(os.path.expanduser(f)).read_text().splitlines()
        except OSError as e:
            sys.exit(f"guard: BLOCKED. The private term list cannot be read ({e.strerror}): {f}")
        out += [x.strip() for x in lines if x.strip() and not x.startswith("#")]
    return [("private term", re.compile("|".join(f"(?:{t})" for t in out).encode(), re.I))] if out else []


RULES = TEXT + private_terms()


def layers(data, depth=0):
    """The bytes themselves, then what is packed inside: archives, compressed PNG text, base64 data URIs."""
    yield "", data
    if depth > 2:
        return
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for i in z.infolist():
                    if i.file_size < 80_000_000:
                        for n, d in layers(z.read(i), depth + 1):
                            yield f"{i.filename}{'!' + n if n else ''}", i.filename.encode() + b"\n" + d
        except (zipfile.BadZipFile, RuntimeError):
            yield "unreadable archive", b""
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        for m in re.finditer(rb"(?:zTXt|iTXt)([^\0]{1,79})\0", data):
            try:
                yield "png text", zlib.decompressobj().decompress(data[m.end() + 1:], 1 << 20)
            except zlib.error:
                pass
    for m in re.finditer(rb"data:[\w/+.-]+;base64,([A-Za-z0-9+/=]{64,})", data):
        try:
            for n, d in layers(base64.b64decode(m[1] + b"=="), depth + 1):
                yield f"embedded data{'!' + n if n else ''}", d
        except ValueError:
            pass


def is_noise(d, m):
    """Short words turn up by chance in compressed data: count a hit in a binary only inside readable text."""
    if b"\0" not in d[:8192]:
        return False
    around = d[max(0, m.start() - 6): m.end() + 6]
    return sum(32 <= c < 127 for c in around) < len(around)


def find(path, d):
    for name, pat in RULES:
        if SKIP_TEXT.search(path) or (name == "e-mail address" and FONT_LICENCE.search(path)):
            continue
        for n, m in enumerate(x for x in pat.finditer(d) if name != "private term" or not is_noise(d, x)):
            if n == 3:
                break
            yield name, m


def scan(path, data):
    """-> list of problems, with the matched text masked so that a report never repeats the secret."""
    out = [] if PATHS_OK.search(path) else [f"{path}: {why}" for p, why in PATHS if re.search(p, path)]
    if len(data) > MAX_KB * 1024:
        out.append(f"{path}: {len(data) // 1024} KB, over the {MAX_KB} KB limit")
    for inner, d in layers(data):
        if inner == "unreadable archive":
            out.append(f"{path}: archive that cannot be opened, so it cannot be checked")
        for name, m in find(path, d):
            s = m[0].decode("utf8", "replace")
            line = d.count(b"\n", 0, m.start()) + 1
            out.append(f"{path}{'!' + inner if inner else ''}:{line}: {name} ({s[:2]}{'*' * min(8, max(1, len(s) - 2))})")
    return out


def blobs(todo):
    """[(object name, path)] -> (path, bytes), read in one git process."""
    if not todo:
        return
    p = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT)
    for spec, path in todo:
        p.stdin.write(spec.encode() + b"\n")
        p.stdin.flush()
        head = p.stdout.readline().split()
        if len(head) != 3 or not head[2].isdigit():
            sys.exit(f"guard: BLOCKED. Cannot read {path} from git.")
        data = p.stdout.read(int(head[2]))
        p.stdout.read(1)
        if head[1] == b"blob":
            yield path, data
    p.stdin.close()
    p.wait()


def check_message(text, where):
    return [f"{where}: {name} ({m[0][:2].decode('utf8', 'replace')}***)" for name, m in find(where, text)]


def check_commits(shas):
    out, seen, todo = [], set(), []
    for sha in shas:
        _, ae, _, ce, body = git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", sha).stdout.decode().split("\0", 4)
        for role, e in (("author", ae), ("committer", ce)):
            if not AUTHOR_OK.search(e) and sha not in KNOWN:
                out.append(f"commit {sha[:8]}: the {role} e-mail is not a no-reply address (GitHub: Settings, Emails, Keep my email addresses private)")
        out += check_message(body.encode(), f"commit {sha[:8]} message")
        for row in git("ls-tree", "-r", "-z", sha).stdout.split(b"\0"):
            if row:
                meta, _, path = row.partition(b"\t")
                key = (meta.split()[2].decode(), path.decode("utf8", "replace"))
                if key not in seen:
                    seen.add(key)
                    todo.append(key)
    for path, data in blobs(todo):
        out += scan(path, data)
    return out


def gitleaks(*args):
    places = [ROOT / ".tools/gitleaks/gitleaks", *(Path(d) / "gitleaks" for d in os.environ.get("PATH", "").split(":"))]
    exe = next((e for e in places if e.is_file()), None)
    if not exe:
        return ["gitleaks is not installed: run tools/guard/install.sh"]
    r = subprocess.run([str(exe), "git", *args, "--config", str(ROOT / ".gitleaks.toml"), "--redact", "--no-banner", "--verbose", "--exit-code", "3", "."],
                       capture_output=True, text=True, cwd=ROOT)
    return [] if r.returncode == 0 else ["gitleaks: " + (r.stdout + r.stderr).strip()[-3000:]]


def new_commits(lines):
    """Commits in this push that the remote does not have yet, oldest last."""
    shas = []
    for line in lines:
        _, sha, _, old = line.split()
        if ZERO.match(sha):
            continue
        r = git("rev-list", sha, "--not", "--remotes", *([] if ZERO.match(old) else [old]))
        if r.returncode:
            r = git("rev-list", sha)
        shas += r.stdout.decode().split()
    return list(dict.fromkeys(shas))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "message":
        text = b"\n".join(x for x in Path(sys.argv[2]).read_bytes().splitlines() if not x.startswith(b"#"))
        bad = check_message(text, "commit message")
    elif mode == "staged":
        email = git("var", "GIT_AUTHOR_IDENT").stdout.decode().partition("<")[2].partition(">")[0]
        bad = [] if AUTHOR_OK.search(email) else ["your git e-mail would become public: git config user.email ID+LOGIN@users.noreply.github.com"]
        names = [n for n in git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").stdout.decode().split("\0") if n]
        for path, data in blobs([(f":{n}", n) for n in names]):
            bad += scan(path, data)
        bad += gitleaks("--pre-commit", "--staged")
    elif mode == "push":
        shas = new_commits(sys.stdin)
        bad = check_commits(shas)
        for sha in shas:
            bad += gitleaks(f"--log-opts=-1 {sha}")
        print(f"guard: checked {len(shas)} commit(s)")
    else:
        bad = check_commits(git("rev-list", "HEAD").stdout.decode().split()) + gitleaks()
    if bad:
        print("guard: BLOCKED\n  " + "\n  ".join(dict.fromkeys(bad)), file=sys.stderr)
        sys.exit(1)
    if mode != "message":
        print("guard: clean")


if __name__ == "__main__":
    main()
