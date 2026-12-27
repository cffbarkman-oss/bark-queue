"""bqlib/state.py: state/<id> reads and writes, the pause file, report paths, the runner lock and the secret markers of an item.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, sys, json, re, time, threading, datetime, fcntl, glob, contextlib
from zoneinfo import ZoneInfo
from bqlib.common import P, STATE, TERMINAL_OK, _IS_RUNNER, now_s
from bqlib.settings import SECRET_NOTE, SETTINGS, current_pool, first_pool, log, plain_under_home, pool_named, relhome, scrub, ss_scan_file

LOCK = threading.RLock()
def sdir(id): d = P("state", id); os.makedirs(d, exist_ok=True); return d
_reads = threading.local()   # .cache: {(id, key): text or None} while this thread is inside state_reads_cached(), else unset or None
@contextlib.contextmanager
def state_reads_cached():
    """cw-poll-state-cache: inside this scope the calling thread reads each state/<id>/<key> file once. Only for a pass that reads
    many rows to order or show them (areas file, QUEUE.md, STATUS.md, the fan-in count), never around a decision to start, label,
    rebind or merge: another process can write state files (bqueue, T3 by hand), and inside a scope such a write is seen by the next
    scope only. Every scope starts empty, also one inside another, whose outer scope then starts again empty; other threads are not
    affected, and the thread's own sset and sdel drop the entry. Usable as a decorator."""
    outer = getattr(_reads, "cache", None); _reads.cache = {}
    try: yield
    finally: _reads.cache = None if outer is None else {}
def state_reads_are_cached():
    """True while the calling thread is inside state_reads_cached()."""
    return getattr(_reads, "cache", None) is not None
def _read_forget(id, key):
    cache = getattr(_reads, "cache", None)
    if cache: cache.pop((id, key), None)
def _state_read(id, key):
    try:
        with open(os.path.join(P("state", id), key)) as f: return f.read().strip()
    except (FileNotFoundError, NotADirectoryError): return None
    except Exception:
        _reads.failed = True   # an unreadable file is not a missing one: never kept in the cache
        return None
def sget(id, key, default=None):
    cache = getattr(_reads, "cache", None)
    if cache is None: v = _state_read(id, key)
    else:
        if (id, key) in cache: v = cache[(id, key)]
        else:
            _reads.failed = False
            v = _state_read(id, key)
            if not _reads.failed: cache[(id, key)] = v
    return default if v is None else v
def sset(id, key, val):
    if key == "note": val = scrub(val)   # queue-08: notes go to STATUS.md, QUEUE.md and the PR's attention comment
    with open(os.path.join(sdir(id), key), "w") as f: f.write(str(val) + "\n")
    _read_forget(id, key)
def status(id): return sget(id, "status")
def secret_hit_files(id):
    """The files (relative to the queue home) recorded in state/<id>/secret-hit."""
    try: return {l.split("\t")[1] for l in open(P("state", id, "secret-hit"), encoding="utf-8").read().splitlines() if l.count("\t") >= 2}
    except Exception: return set()
def secret_mark(id, path, kinds, why=None, block=True):
    """Record a hit for the item: one line (time, file, kinds) in state/<id>/secret-hit, and the log line. Never the value.
    block=False (settings secret_block_on_logs = false, for a file under logs/): recorded in state/<id>/secret-seen instead,
    which blocks nothing."""
    rel = relhome(path); tail = "" if block else "; not blocking (settings secret_block_on_logs = false)"
    with LOCK:
        with open(os.path.join(sdir(id), "secret-hit" if block else "secret-seen"), "a", encoding="utf-8") as f: f.write(f"{now_s()}\t{rel}\t{','.join(kinds)}\n")
    if why: log(f"{id}: secret scan could not check {rel} ({why}); " + ("counted as a possible secret (fail closed)" if block else "not blocking (settings secret_block_on_logs = false)"))
    else: log(f"{id}: secret redacted in {rel} (shape: {', '.join(kinds)}; the value is not logged{tail})")
def secret_scan_targets(id):
    """Requirement 4: the item's logs/<id>/, its review files and its report; plus the state files made from its transcripts."""
    out = [os.path.join(dp, f) for dp, _, fn in os.walk(P("logs", id)) for f in fn]
    out += glob.glob(P("reviews", glob.escape(id) + ".round*"))
    out += [p for p in glob.glob(P("reports", "*", glob.escape(id) + ".md")) if plain_under_home(p)]   # never through a folder link (run_research refuses those)
    out += [P("state", id, n) for n in ("implement-summary.md", "implement-summary-comment.md", "fix-pending.json", "attention-comment.md", "review-verdicts.json")]
    return sorted(p for p in set(out) if os.path.lexists(p))
def secret_sweep(id, paths=None):
    """Scan the given files (default: all of the item's, secret_scan_targets) and redact them in place. A file with a hit, or
    one that cannot be checked, is recorded with secret_mark. Returns the files that block the item.
    settings secret_block_on_logs = false: a hit in a file under logs/ (a transcript holds every tool output of an OpenCode run,
    so repository fixtures and lock files show up there) is still redacted and logged, but blocks nothing; a text made from
    the transcript is scanned itself before it is posted, and again when the item ends."""
    if not SETTINGS.get("secret_scan", True): return []   # rollback switch (HOWTO); on by default
    found = []
    for p in (secret_scan_targets(id) if paths is None else [x for x in paths if os.path.lexists(x)]):
        block = bool(SETTINGS.get("secret_block_on_logs", True)) or not path_inside(p, P("logs"))
        try: kinds = ss_scan_file(p)
        except Exception as e:
            secret_mark(id, p, ["unscanned"], why=f"{type(e).__name__}: {str(e)[:80]}", block=block); found += [p] if block else []; continue
        if kinds: secret_mark(id, p, kinds, block=block); found += [p] if block else []
    return found
def secret_gate(id, st, note):
    """Called when an item is about to end (setstatus with a terminal status): scan its files first. With a recorded hit the
    item ends `done-blocked` with the note "possible secret in transcript" (owner Q2). An item that had failed or made no changes
    ends `failed` with the same note, so it never counts as done for the items that depend on it. The outcome it would have
    had is kept in state/<id>/secret-outcome for `bqueue secret-clear`."""
    if not SETTINGS.get("secret_scan", True): return st, note
    try: secret_sweep(id)
    except Exception as e: secret_mark(id, P("logs", id), ["unscanned"], why=f"sweep failed, {type(e).__name__}: {str(e)[:80]}")
    files = sorted(secret_hit_files(id))
    if not files and not os.path.lexists(P("state", id, "secret-hit")): return st, note
    if not str(note or "").startswith(SECRET_NOTE):
        sset(id, "secret-outcome", json.dumps({"status": st, "note": note if note is not None else (sget(id, "note") or "")}))
    return ("done-blocked" if st in TERMINAL_OK else "failed"), (
        f"{SECRET_NOTE}: {len(files)} file(s) redacted or unchecked ({', '.join(files)[:200]}); none of them was posted to GitHub; "
        f"the item had ended '{st}'. T3: read them, then `bqueue secret-clear {id}` (HOWTO)")

# ---------- rate limits ----------
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# queue-36 (rev-bq-08 rn1-003): a zone written after a reset time: "(Europe/Stockholm)", or a bare UTC / GMT / Z with an optional
# offset ("00:00 UTC", "7am GMT+1", "00:00Z"). The bare token is captured whole up to a space or a stop and checked by reset_zone.
RESET_TZ = r"(?:\s*\(([^)]+)\)|\s*((?:UTC|GMT)[^\s,;)]*|(?-i:Z)(?!\w)))?"
def reset_zone(paren=None, bare=None):
    """The tzinfo of a reset time. UTC, GMT or Z (alone or with a +/-hh[:mm] offset of at most 14 h) is that fixed offset, in
    parentheses or not; any other UTC form is None, so the caller returns None (30-minute default), never local time. No zone is
    local time, as before; a parenthesised name the zone database knows is that zone, an unknown one falls back to local time."""
    local = datetime.datetime.now().astimezone().tzinfo
    s = bare if bare is not None else (paren.strip() if paren and re.match(r"\s*(?:UTC|GMT|Z)(?![a-z])", paren, re.I) else None)
    if s is not None:
        m = re.fullmatch(r"(?:UTC|GMT|Z)(?:\s*([+-])\s*(\d{1,2})(?::?([0-5]\d))?)?", s.strip().rstrip("."), re.I)
        if not m: return None
        sign, hh, mm = m.groups(); off = int(hh or 0) * 60 + int(mm or 0)
        if off > 14 * 60: return None
        return datetime.timezone(datetime.timedelta(minutes=-off if sign == "-" else off))
    if paren:
        try: return ZoneInfo(paren)
        except Exception: return local
    return local
def parse_reset(text):
    """Reset time from a limit message: 'resets 9:10pm (Europe/Stockholm)', 'resets Wed 7am (...)' or 'resets Dec 10, 7am (...)'.
    queue-36: an explicit UTC / GMT / Z zone is honoured (reset_zone); an unreadable one gives None, never local time."""
    m = re.search(r"limit reached\|(\d{10})\b", text)   # old form: "Claude AI usage limit reached|<epoch>"
    if m: return float(m.group(1))
    m = re.search(r"resets? in\s+(?:(\d+)\s*d(?:ays?)?,?\s*)?(?:(\d+)\s*h(?:ours?|rs?)?,?\s*)?(?:(\d+)\s*m(?:in(?:ute)?s?)?)?", text, re.I)
    if m and any(m.groups()):   # relative form: "resets in 1h 15m" (OpenCode Go)
        return time.time() + int(m.group(1) or 0) * 86400 + int(m.group(2) or 0) * 3600 + int(m.group(3) or 0) * 60
    m = re.search(r"resets? (?:at )?(?:(tomorrow) (?:at )?)?([01]?\d|2[0-3]):([0-5]\d)(?!\s*[ap]m)" + RESET_TZ, text, re.I)
    if m:   # 24-hour form: "resets at 07:00", "resets tomorrow at 07:00" (rev-bq-02 bq2-003), "resets at 00:00 UTC" (queue-36)
        tmr, hh, mm, tz, bare = m.groups()
        z = reset_zone(tz, bare)
        if z is None: return None
        n = datetime.datetime.now(z); t = n.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if tmr: t += datetime.timedelta(days=1)
        while t <= n: t += datetime.timedelta(days=1)
        return t.timestamp()
    tomorrow = bool(re.search(r"resets? tomorrow", text, re.I))
    text = re.sub(r"(resets?) tomorrow (?:at )?", r"\1 ", text, flags=re.I)
    m = re.search(r"resets? (?:at )?(?:(\w{3})\w* (?:(\d{1,2}),? (?:at )?)?)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)" + RESET_TZ, text, re.I)
    if not m: return None
    word, day, hh, mm, ap, tz, bare = m.groups()
    z = reset_zone(tz, bare)
    if z is None: return None
    h = int(hh) % 12 + (12 if ap.lower() == "pm" else 0)
    n = datetime.datetime.now(z)
    t = n.replace(hour=h, minute=int(mm or 0), second=0, microsecond=0)
    w = (word or "").lower()[:3]
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    try:
        if w in MONTHS and day:
            t = t.replace(month=MONTHS.index(w) + 1, day=int(day))
            if t <= n: t = t.replace(year=t.year + 1)
            return t.timestamp()
        if w in days:
            t += datetime.timedelta(days=(days.index(w) - t.weekday()) % 7)
            while t <= n: t += datetime.timedelta(days=7)
            return t.timestamp()
    except Exception: return None
    if word: return None  # an unknown word before the time: let the caller fall back to 30 minutes
    if tomorrow: t += datetime.timedelta(days=1)
    while t <= n: t += datetime.timedelta(days=1)
    return t.timestamp()
def pause_file(provider, pool=None):
    """queue-60: Claude and Fable pauses are per Claude pool.
    The default pool is this thread's (current_pool).
    The first pool keeps state/pause-until and state/pause-fable.
    Another pool has state/pause-until-<name> and state/pause-fable-<name>."""
    p = (pool or current_pool()) if provider in ("claude", "fable") else None
    tail = f"-{p['name']}" if p and p.get("config_dir") else ""
    return P("state", "pause-until" + tail) if provider == "claude" else P("state", f"pause-{provider}{tail}")
def pause_until(provider="claude", pool=None):
    if provider == "haiku": provider = "claude"   # Haiku shares the Claude account limits
    try: return float(open(pause_file(provider, pool)).read().strip())
    except Exception: return 0.0
def set_pause(epoch, provider="claude", pool=None):
    """Pause `provider` until `epoch`; a pause is never shortened.
    A limit pauses only the Claude pool that hit it.
    queue-60: the file is written whole, a temp file and then a rename.
    Rows that hit one limit together set it at once.
    An in-place write let a worker read the empty file as no pause."""
    with LOCK:
        os.makedirs(STATE, exist_ok=True)
        if epoch > pause_until(provider, pool):
            f = pause_file(provider, pool); tmp = f"{f}.tmp{os.getpid()}"
            with open(tmp, "w") as fh: fh.write(f"{epoch}\n")
            os.replace(tmp, f)
def item_pool(id):
    """queue-60: the Claude pool item `id` runs on.
    It is the pool recorded in state/<id>/pool, while still configured.
    Else it is the first pool.
    With one pool nothing is recorded."""
    return pool_named((sget(id, "pool") or "").strip()) or first_pool()
def path_inside(p, root):
    p, root = os.path.abspath(str(p)), os.path.abspath(str(root))
    return p == root or p.startswith(root.rstrip("/") + "/")
def sdel(id, key):
    try: os.remove(os.path.join(P("state", id), key))
    except Exception: pass
    _read_forget(id, key)
def report_dir():
    d = P("reports", datetime.date.today().isoformat()); os.makedirs(d, exist_ok=True); return d
def report_path(id): return os.path.join(report_dir(), f"{id}.md")
REPORT_MIN_BYTES = 200   # run_research: a file this size or smaller is no report
def report_written(rp, since=None):
    """True when `rp` is a plain file (not a link) of more than REPORT_MIN_BYTES bytes, last written at or after `since` (an epoch;
    2 s of slack for coarse file times) when given. queue-36: a research run that wrote its report is never a usage limit."""
    try:
        if not rp or os.path.islink(rp) or not os.path.isfile(rp) or os.path.getsize(rp) <= REPORT_MIN_BYTES: return False
        return since is None or os.path.getmtime(rp) >= since - 2
    except OSError: return False
def fix_rounds_used(id):
    try: return max(0, int(sget(id, "fix-rounds") or 0))
    except ValueError: return 0
_RUNNER_LOCK = [None]
def acquire_runner_lock():
    os.makedirs(STATE, exist_ok=True)
    fh = open(P("state", "runner.lock"), "w")
    try: fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: print("bqueue runner already running"); sys.exit(0)
    fh.write(str(os.getpid())); fh.flush(); _IS_RUNNER[0] = True; _RUNNER_LOCK[0] = fh; return fh
def release_runner_lock():
    """Drop the runner lock and close its fd so os.execv can start a new runner in the same tmux session (P0 drain-restart).
    flock is released when the fd closes; leaving it open would make the execv'd process see 'already running'."""
    fh = _RUNNER_LOCK[0]; _RUNNER_LOCK[0] = None; _IS_RUNNER[0] = False
    if fh is None: return
    try: fcntl.flock(fh, fcntl.LOCK_UN)
    except Exception: pass
    try: fh.close()
    except Exception: pass
def history_stamp(id, exts):
    """queue-40: (state/<id>/history, a stamp no file <stamp>.<ext> of `exts` uses yet). The stamp is the local time to the
    second, with -2, -3, ... added when two archives fall in the same second. The folder is made when missing."""
    hd = os.path.join(sdir(id), "history"); os.makedirs(hd, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S"); stamp, n = ts, 2
    while any(os.path.lexists(os.path.join(hd, f"{stamp}.{k}")) for k in exts): stamp, n = f"{ts}-{n}", n + 1
    return hd, stamp
RETRYABLE = ("failed", "no-changes")
RETRY_ARCHIVE = ("note", "end", "status")   # status last: the item reads as queued only once its old note is put away
