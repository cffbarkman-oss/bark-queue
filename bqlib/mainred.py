"""bqlib/mainred.py: a diagnosis row when BLOOM main stays red (queue-64).

Owner decision: Charlie, 18 Dec 2026, Q2 A.
T3's steps: docs/howto.d/queue-64-main-red-autodiagnose.md.
The module map and layers: docs/bqueue-modules.md."""
import os, re, glob, json, stat, time, datetime, tempfile
from bqlib.common import HELD_TSV, P, QUEUE_TSV, STATE
from bqlib.settings import REPOS, SETTINGS, log, relhome
from bqlib.tsv import HEADER, kind_of, parse_tsv
from bqlib.github import main_red, main_red_runs
from bqlib.refill import add_check, append_rows, refill_gate

# Why: on 18 Dec BLOOM main was red for 8 h (11:42-20:12) and nobody acted on it.
# The cause was a classifier that refused a new log line (bark-queue #52).
# Owner Q2 A: after 30 min of red the runner queues one research row.
# That row finds the cause and drafts the fix; merges stay with T3.
# No gate is weakened, and nothing new merges under MAIN-RED.
# The age of the red comes from main-watch.log, never from file times on disk.
# hooks/main-watch.sh rewrites MAIN-RED on every tick.
# It logs "MAIN RED: <first failing run>" just once, when the red begins.
# Each red sha gets the row once, through the add path of `bqueue add`.
# So add_check and the planning gate decide, as for the auto-refill.
# A red with REGISTERS-STALE beside it may be stale registers only.
# Then T3's refresh PR is the fix, and the runner adds no row.
DIAG_DEFAULTS = {"enabled": True, "after_minutes": 30}
DIAG_MAX_MINUTES = 1440   # after_minutes: a whole number from 1 to a day
DIAG_REPO, DIAG_MODEL, DIAG_KIND = "BLOOM", "opus", "research"
DIAG_ID_RE = re.compile(r"diag-main-red-[0-9a-f]{8}")
DIAG_SHA_RE = re.compile(r"[0-9a-f]{8,40}")
DIAG_STATE = "main-red-autodiagnose.json"   # under state/: one entry per red sha8
DIAG_KEEP = 200   # entries kept in that file, newest first
DIAG_VIA = "main-red-autodiagnose"   # "<id>: queued by bqueue main-red-autodiagnose" in logs/runner.log
REGSTALE_FILE = P("REGISTERS-STALE")
WATCH_LOG = P("logs", "main-watch.log")   # hooks/main-watch.sh: $Q/logs/main-watch.log, Q = the queue home
WATCH_TAIL_MAX = 8 * 1024 * 1024   # read at most this much of the log, from its end
WATCH_LINE_RE = re.compile(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) (\S+) (.*)")   # date '+%F %T %Z' <message>
WATCH_RED = "MAIN RED:"   # then the first failing run; a stripped trailing space still counts
WATCH_ENDS = ("main green again; removed MAIN-RED", "removed MAIN-RED: ")   # the two lines that end a red
# date's %Z names a zone by its abbreviation; these mean one offset each.
# Any other name is read in the runner's own zone; failing that, the age is unknown.
WATCH_TZ = {"UTC": 0, "GMT": 0, "Z": 0, "CET": 3600, "CEST": 7200}
WATCH_OFFSET_RE = re.compile(r"([+-])(\d{2})(\d{2})")
# What the prompt may quote from MAIN-RED: a workflow name, a conclusion and an Actions run URL of the repo
RUN_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,79}")
RUN_CONCLUSION_RE = re.compile(r"[a-z_]{1,32}")
REPORT_DATE_GLOB = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"   # the reports/<date> folders of report_dir()
_DIAG_SAID = {}

def _diag_note(key, msg):
    """Log msg once while it stays the same for key: a state that lasts many passes gives one line."""
    if _DIAG_SAID.get(key) != msg:
        _DIAG_SAID[key] = msg; log(msg)
def diag_cfg():
    """settings main_red_autodiagnose over DIAG_DEFAULTS, as (config, None).

    (None, why) for a malformed value: no row is added then.
    enabled must be true or false.
    after_minutes is a whole number from 1 to 1440.
    Unknown keys are malformed; keys starting with _ are notes."""
    s = SETTINGS.get("main_red_autodiagnose", DIAG_DEFAULTS)
    if not isinstance(s, dict): return None, "settings main_red_autodiagnose is not a JSON object"
    extra = sorted(str(k) for k in s if k not in DIAG_DEFAULTS and not str(k).startswith("_"))
    if extra: return None, f"settings main_red_autodiagnose has unknown keys: {','.join(extra)}"
    c = dict(DIAG_DEFAULTS); c.update(s)
    if not isinstance(c["enabled"], bool): return None, "main_red_autodiagnose.enabled is not true or false"
    n = c["after_minutes"]
    if type(n) is not int or not 1 <= n <= DIAG_MAX_MINUTES:
        return None, f"main_red_autodiagnose.after_minutes is not a whole number 1-{DIAG_MAX_MINUTES}"
    return c, None
def diag_row(it):
    """True for a diagnosis row as the runner adds it: its id, repo BLOOM and kind research."""
    return bool(DIAG_ID_RE.fullmatch(str(it.get("id") or ""))) and it.get("repo") == DIAG_REPO and kind_of(it) == DIAG_KIND
def diag_first(it):
    """True when the row starts before every other row (bqlib/scheduler.py start_first_rank).

    Only while the setting is valid and on, so enabled false undoes the order."""
    if not diag_row(it): return False
    cfg, bad = diag_cfg()
    return not bad and cfg["enabled"]

# ---------- the age of the red: main-watch.log ----------
def watch_time(day, hms, tz):
    """Epoch seconds of one main-watch.log time stamp, or None when it cannot be read.

    tz is date's %Z: UTC, GMT, CET or CEST, or a +hhmm offset.
    Any other name must be the runner's own zone name at that time.
    The DST hour that repeats is told apart by its name (CET or CEST)."""
    try: naive = datetime.datetime.strptime(f"{day} {hms}", "%Y-%m-%d %H:%M:%S")
    except ValueError: return None
    m = WATCH_OFFSET_RE.fullmatch(tz)
    if m: off = (1 if m.group(1) == "+" else -1) * (int(m.group(2)) * 3600 + int(m.group(3)) * 60)
    elif tz in WATCH_TZ: off = WATCH_TZ[tz]
    else:
        hits = {int(c.timestamp()) for c in (naive.replace(fold=f).astimezone() for f in (0, 1)) if c.tzname() == tz}
        return hits.pop() if len(hits) == 1 else None
    return int(naive.replace(tzinfo=datetime.timezone(datetime.timedelta(seconds=off))).timestamp())
def _tail_lines(path, limit=None, block=65536):
    """The file's lines, newest first, read from the last `limit` bytes (default WATCH_TAIL_MAX).

    Never through a symlink, never blocking on a FIFO.
    Bytes appended while it reads are not seen."""
    limit = WATCH_TAIL_MAX if limit is None else limit
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode): raise OSError("not a plain file")
        pos, rest = st.st_size, b""
        while pos > 0 and st.st_size - pos < limit:
            n = min(block, pos, limit - (st.st_size - pos)); pos -= n
            f.seek(pos); parts = (f.read(n) + rest).split(b"\n")
            rest = parts[0]   # may be cut: it is completed by the next block
            for ln in reversed(parts[1:]): yield ln.decode("utf-8", "replace")
        if pos == 0: yield rest.decode("utf-8", "replace")   # the file's first line, whole
def red_since():
    """(epoch, first failing run) from the "MAIN RED:" line that began the current red, or (None, why).

    The log is read from its end; the first red or end line decides.
    An end line ("removed MAIN-RED") first means the line of this red is not in the log.
    So is a missing, unreadable or cut log: the age is unknown then."""
    rel = relhome(WATCH_LOG)
    try:
        for ln in _tail_lines(WATCH_LOG):
            m = WATCH_LINE_RE.fullmatch(ln.rstrip("\r"))
            if not m: continue
            msg = m.group(4)
            if msg.startswith(WATCH_RED):
                t = watch_time(m.group(1), m.group(2), m.group(3))
                if t is None: return None, f"the time of its MAIN RED: line ({m.group(1)} {m.group(2)} {m.group(3)[:8]}) cannot be read"
                return t, msg[len(WATCH_RED):].strip()
            if msg.startswith(WATCH_ENDS): return None, f"{rel} has an end line after its last MAIN RED: line"
    except FileNotFoundError: return None, f"there is no {rel}"
    except OSError as e: return None, f"{rel} is unreadable ({type(e).__name__})"
    return None, f"{rel} has no MAIN RED: line within its last {WATCH_TAIL_MAX} bytes"

# ---------- the row and its prompt ----------
def diag_line(id, sha8):
    """The row as queue.tsv holds it: BLOOM, @trunk, opus, kind research, no areas."""
    return "\t".join([id, DIAG_REPO, "@trunk", DIAG_MODEL, f"{id}.md", "-", "-", "-",
                      f"Diagnose red BLOOM main at {sha8}: root cause and drafted fix (queue-64)", "-", DIAG_KIND])
def _run_lines(runs, slug):
    """The failing runs of MAIN-RED as prompt lines, and how many were withheld.

    Only a plain name and an Actions run URL of the repo are quoted."""
    url_re = re.compile(r"https://github\.com/" + re.escape(slug) + r"/actions/runs/\d+(?:/attempts/\d+|/job/\d+)?")
    out, held = [], 0
    for name, sha, concl, url in runs:
        if not (RUN_NAME_RE.fullmatch(name) and DIAG_SHA_RE.fullmatch(sha) and RUN_CONCLUSION_RE.fullmatch(concl) and url_re.fullmatch(url)):
            held += 1; continue
        out.append(f"- {name} at {sha[:8]}, {concl}: {url}")
    return out, held
def diag_prompt(id, sha8, runs, slug, since, age_s):
    """The research prompt: the failing run URLs, the four kinds of red, and the fix to draft."""
    at = datetime.datetime.fromtimestamp(since).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    lines, held = _run_lines(runs, slug)
    # only the date folders of report_dir(): agents can write in reports/, and the folder name goes into the prompt
    rep = sorted(glob.glob(os.path.join(glob.escape(P("reports")), REPORT_DATE_GLOB, f"main-red-{runs[0][1]}.md")))
    L = [f"# {id}: why is BLOOM main red at {sha8}, and what is the fix?", "",
         "The runner queued this row (queue-64; owner decision Q2 A, 18 Dec 2026).",
         f"BLOOM main has been red for {age_s // 60} minutes.",
         f"It turned red at {at} (the MAIN RED: line in logs/main-watch.log).",
         "REGISTERS-STALE was absent when the row was added, so main-watch did not judge this red to be stale registers only.",
         "This is a research row: you write one report and change nothing else.",
         "Merges stay with T3 and the merge loop.", "",
         f"## Failing runs (MAIN-RED, as hooks/main-watch.sh saw them; repo {slug})", ""]
    L += lines or ["- (MAIN-RED quotes no run URL the runner accepts)"]
    if held: L.append(f"- ({held} other MAIN-RED line(s) are not a plain run of {slug}; withheld here)")
    if not lines or held: L.append(f"- Find the runs yourself: `gh run list -R {slug} --branch main --event push -L 20`")
    if rep: L.append(f"- The runner's P0 report (queue home): {relhome(rep[0])}; it lists the files the breaking merge changed")
    L += ["", "## What the report must answer", "",
          "1. **The root cause.** For each failing run give the failing job and step, and the first real error line.",
          f"   Read it with `gh run view <run-id> -R {slug} --log-failed`.",
          "   Then name the commit on main that brought the failure in, with `file:line` evidence.",
          "2. **The kind of red.** Pick exactly one, and give the evidence for it:",
          "   - *stale registers*: only the aggregate register gates fail, each in its staleness form (index, counts, map, selftest, unit tests);",
          "   - *classifier gap*: the red is stale registers only, but a runner classifier refused it",
          "     (bark-queue `hooks/regstale.py` or `hooks/main-watch.sh`), as on 18 Dec (bark-queue #52);",
          "   - *flaky job*: the job failed on infrastructure (timeout, lost runner, network), or a rerun of the same commit passed;",
          "   - *real regression*: the code on main is wrong.",
          "3. **The exact fix.**",
          f"   - Code (a real regression or a classifier gap): draft it as the branch `fix/main-red-{sha8}`.",
          "     Write the patch next to your report: the same file name, ending in `.patch` instead of `.md`.",
          "     It is `git diff` output that applies with `git apply` to main of the repo the fix belongs in (BLOOM or bark-queue).",
          "     Then give the draft PR: title, body, commit subject and areas.",
          "     Add a queue row for T3 to add (id, repo, areas, model, why); that row opens the draft PR with the usual reviews.",
          "     Its full CI goes through `bqueue dispatch-full --main-fix`, the only full-CI path under MAIN-RED.",
          "   - Not code (a flaky job or stale registers): report only, with the one step T3 takes next.",
          "     That is the rerun command, or the registers refresh PR (`~/bin/t3-registers-refresh.sh`).", "",
          "## Rules for this row", "",
          "- Do not rerun, cancel or dispatch a workflow, and change nothing on GitHub: T3 does those steps.",
          "- Do not weaken a gate, skip a test or loosen a check in the fix you draft.",
          "- Mark anything you could not verify as unverified."]
    return "\n".join(L) + "\n"

# ---------- the state: once per red sha ----------
def diag_load():
    """(state, None) from state/main-red-autodiagnose.json; a missing file is a fresh one.

    The shape: {"shas": {sha8: {"id", "result", "ts", ...}}}.
    (None, why) when it is unreadable or has another shape.
    Then nothing is added, since "once per sha" cannot be checked."""
    p = P("state", DIAG_STATE)
    try:
        with open(p, encoding="utf-8") as f: raw = json.load(f)
    except FileNotFoundError: return {"shas": {}}, None
    except (OSError, ValueError) as e: return None, f"{relhome(p)} is unreadable ({type(e).__name__})"
    shas = raw.get("shas") if isinstance(raw, dict) else None
    ok = isinstance(shas, dict) and all(isinstance(v, dict) and type(v.get("ts")) is int for v in shas.values())
    return ({"shas": shas}, None) if ok else (None, f"{relhome(p)} is malformed")
def diag_save(st):
    """Write the state whole, by a temp file and a rename, and keep the newest DIAG_KEEP entries."""
    keep = sorted(st["shas"].items(), key=lambda kv: (-kv[1]["ts"], kv[0]))[:DIAG_KEEP]
    st["shas"] = dict(keep)
    os.makedirs(STATE, exist_ok=True)
    p = P("state", DIAG_STATE); tmp = f"{p}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f: f.write(json.dumps(st, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)
def _record(st, sha8, id, result, now, **extra):
    at = datetime.datetime.fromtimestamp(now).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    st["shas"][sha8] = dict({"id": id, "result": result, "ts": int(now), "at": at}, **extra); diag_save(st)

# ---------- the tick ----------
def main_red_autodiagnose_tick(now=None):
    """queue-64: run once per pass, after main_red_tick (bqlib/status.py _loop_once).

    MAIN-RED must exist, and REGISTERS-STALE must not.
    Once the red is after_minutes old, add diag-main-red-<sha8> for the first failing sha.
    Returns the id added, or None.
    It never raises: an error is logged once, and the pass adds nothing."""
    now = time.time() if now is None else now
    try:
        if not main_red():
            _DIAG_SAID.clear(); return None
        return _diag_pass(now)
    except Exception as e:
        _diag_note("error", f"main-red autodiagnose: error {type(e).__name__}; no diagnosis row this pass (queue-64)")
        return None
def _diag_pass(now):
    cfg, bad = diag_cfg()
    if bad:
        _diag_note("cfg", f"main-red autodiagnose: off ({bad}) (queue-64)"); return None
    _DIAG_SAID.pop("cfg", None)
    if not cfg["enabled"]: return None
    if os.path.lexists(REGSTALE_FILE):
        _diag_note("stale", "main-red autodiagnose: REGISTERS-STALE exists, so the red may be stale registers only; no diagnosis row (queue-64)")
        return None
    _DIAG_SAID.pop("stale", None)
    runs = main_red_runs()
    sha = runs[0][1] if runs else ""
    if not DIAG_SHA_RE.fullmatch(sha):
        _diag_note("runs", "main-red autodiagnose: MAIN-RED names no failing run with a sha; no diagnosis row (queue-64)"); return None
    slug = (REPOS.get(DIAG_REPO) or {}).get("slug") or ""
    if not slug:
        _diag_note("repo", f"main-red autodiagnose: repos.json has no slug for {DIAG_REPO}; no diagnosis row (queue-64)"); return None
    sha8 = sha[:8]; id = f"diag-main-red-{sha8}"
    st, sbad = diag_load()
    if sbad:
        _diag_note("state", f"main-red autodiagnose: {sbad}, so once per sha cannot be checked; no diagnosis row until T3 checks it (queue-64)")
        return None
    if sha8 in st["shas"]: return None   # once per red sha, whatever came of it
    since, why = red_since()
    if since is None:
        _diag_note("age", f"main-red autodiagnose: the age of the red is unknown ({why}); no diagnosis row (queue-64)"); return None
    _DIAG_SAID.pop("age", None)
    age = int(now) - since
    if age < cfg["after_minutes"] * 60: return None
    if id in {i["id"] for i in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)} or os.path.isdir(P("state", id)):
        _record(st, sha8, id, "present", now)
        log(f"main-red autodiagnose: {id} is already known to the queue; not added again (queue-64)"); return None
    return _diag_add(st, id, sha8, runs, slug, since, age, now)
def _diag_add(st, id, sha8, runs, slug, since, age, now):
    """The add path of `bqueue add` for this one row: add_check, then the planning gate with no override, then append_rows."""
    with tempfile.TemporaryDirectory(prefix="bq-mainred-") as stage:
        line = diag_line(id, sha8)
        with open(os.path.join(stage, f"{id}.md"), "w", encoding="utf-8") as f: f.write(diag_prompt(id, sha8, runs, slug, since, age))
        with open(os.path.join(stage, "rows.tsv"), "w", encoding="utf-8") as f: f.write(HEADER + line + "\n")
        it = parse_tsv(os.path.join(stage, "rows.tsv"))[0]
        errs, warns = add_check([it], stage)
        if errs:
            why = "; ".join(errs)[:400]; _record(st, sha8, id, "refused", now, why=why)
            log(f"main-red autodiagnose: {id} refused by the bqueue add checks: {why}; not tried again for {sha8} (queue-64)"); return None
        verdict, note = refill_gate(it, stage)
        if verdict == "unknown":
            _diag_note("gate", f"main-red autodiagnose: the planning gate could not finish, {id} waits (queue-64): {note[:200]}"); return None
        _DIAG_SAID.pop("gate", None)
        if verdict == "refused":
            _record(st, sha8, id, "refused", now, why=note[:400])
            log(f"main-red autodiagnose: {id} refused by the planning gate: {note[:300]}; not tried again for {sha8} (queue-64)"); return None
        _record(st, sha8, id, "added", now, since=since)   # recorded first: a failed append never adds the row twice
        try: append_rows([it], [line], stage, QUEUE_TSV, via=DIAG_VIA)
        except Exception as e:
            _record(st, sha8, id, "error", now, why=f"{type(e).__name__}: {str(e)[:200]}")
            log(f"main-red autodiagnose: {id} not added, append error {type(e).__name__}; T3 checks queue.tsv (queue-64)"); return None
    more = "; ".join(x for x in ("; ".join(warns), note) if x)
    log(f"main-red autodiagnose: {id} added: BLOOM main red for {age // 60} min (queue-64)" + (f"; warnings: {more[:300]}" if more else ""))
    return id

# ---------- STATUS.md ----------
def diag_status_note(now=None):
    """One sentence for the P0 main-red line of STATUS.md: what the autodiagnosis did or waits for."""
    now = time.time() if now is None else now
    cfg, bad = diag_cfg()
    if bad: return f"Autodiagnosis off: {bad} (queue-64)."
    if not cfg["enabled"]: return "Autodiagnosis off (settings main_red_autodiagnose.enabled) (queue-64)."
    if os.path.lexists(REGSTALE_FILE): return "No autodiagnosis: REGISTERS-STALE exists (queue-64)."
    runs = main_red_runs(); sha = runs[0][1] if runs else ""
    if not DIAG_SHA_RE.fullmatch(sha): return "No autodiagnosis: MAIN-RED names no failing sha (queue-64)."
    sha8 = sha[:8]; id = f"diag-main-red-{sha8}"
    st, sbad = diag_load()
    if sbad: return f"No autodiagnosis: {sbad} (queue-64)."
    e = st["shas"].get(sha8)
    if e: return f"Autodiagnosis {e.get('id', id)}: {e.get('result', '?')} at {e.get('at', '?')} (queue-64)."
    since, why = red_since()
    if since is None: return f"No autodiagnosis yet: the age of the red is unknown ({why}) (queue-64)."
    left = cfg["after_minutes"] * 60 - (int(now) - since)
    return (f"Autodiagnosis {id} in {-(-left // 60)} min if main stays red (queue-64)." if left > 0
            else f"Autodiagnosis {id} is due: the next pass adds it once the planning gate can finish (queue-64).")
