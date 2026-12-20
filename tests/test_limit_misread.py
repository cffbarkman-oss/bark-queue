"""queue-36-limit-misread (rev-bq-08 rn1-003): a successful answer that quotes a rate limit no longer pauses a pool.
Run: python3 -I tests/test_limit_misread.py (prints "all probes pass"). Offline and deterministic: a scratch BQ_HOME, a dry
run, a fake agent result, no network, no sleep. TZ is set to America/New_York so a UTC time read as local time shows.
Groups:
 (1) is_limit_error on successful runs: quoted limits are answers; zero output tokens or the CLI's own message are limits;
     a research run that wrote its report is never one.
 (2) is_limit_error on failed runs: every rule from before is kept.
 (3) parse_reset: UTC, GMT and Z are honoured; an unreadable UTC form is None; no zone is still local time.
 (4) the real run_agent loop: no pool pause for the three answers or a research report, a pause for the real CLI message."""
import os, sys, tempfile, importlib.util, json, shutil, time, datetime

os.environ["TZ"] = "America/New_York"; time.tzset()   # local midnight is UTC-5 or UTC-4 (never 00:00 UTC)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tempfile.tempdir = None   # an earlier test under discover may have removed its TMPDIR
HOME = tempfile.mkdtemp(prefix="bqlimit-")
for d in ("state", "prompts", "logs", "tmp"): os.makedirs(os.path.join(HOME, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(HOME, "templates"))
for f in ("models.json", "opencode-permissions.json"): shutil.copy(os.path.join(ROOT, f), HOME)
open(os.path.join(HOME, "prompts", "p.md"), "w").write("Do the thing.\n")
json.dump({"rate_limit_max_retries": 1}, open(os.path.join(HOME, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(HOME, "repos.json"), "w"))
os.environ.update(BQ_HOME=HOME, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(HOME, "QUEUE.md"), BQ_STUB_SECONDS="0", TMPDIR=os.path.join(HOME, "tmp"))
for k in ("BQ_DRY_LEAK", "BQ_FAKE_RESET_SECONDS"): os.environ.pop(k, None)
tempfile.tempdir = None
spec = importlib.util.spec_from_file_location("bq_limit", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# the three short successful answers of rev-bq-08 rn1-003
ANSWERS = ["Jupiter's free-tier rate limit resets at 00:00 UTC", "You have hit your secondary rate limit", "rate_limit_error (429)"]
# the Claude CLI's own limit messages, as seen on this host and in tests/test_bqueue.py (exact CLI text unverified)
CLI = ["You've hit your session limit · resets 1am (Europe/Stockholm)", "You've hit your 5-hour limit · resets 9:10pm (Europe/Stockholm)",
       "You've reached your Fable limit · resets Dec 10, 7am", "You're out of extra usage · resets 3pm",
       "5-hour limit reached ∙ resets 3pm", "Claude AI usage limit reached|1765400000",
       "Claude usage limit reached. Your limit will reset at 3pm (Europe/Stockholm)."]
OK = {"is_error": False, "usage": {"input_tokens": 1200, "output_tokens": 37}}
ZERO = {"is_error": False, "usage": {"input_tokens": 0, "output_tokens": 0}}

# ---- (1) successful runs ----
for a in ANSWERS:
    check(f"1 strict regex still sees a limit in {a!r} (the old code paused here)", bool(bq.STRICT_LIMIT_RE.search(a)))
    for name, d in (("with output tokens", OK), ("without usage", {}), ("empty usage", {"usage": {}})):
        check(f"1 no limit {name}: {a!r}", bq.is_limit_error(d, a, "", 0) is False)
for c in CLI:
    check(f"1 CLI message is a limit, no usage: {c!r}", bq.is_limit_error({}, c, "", 0) is True)
    check(f"1 CLI message is a limit, zero output tokens: {c!r}", bq.is_limit_error(ZERO, c, "", 0) is True)
    check(f"1 CLI message after spaces: {c!r}", bq.is_limit_error({}, "\n  " + c + "\n", "", 0) is True)
    check(f"1 a quoted CLI message is an answer: {c!r}", bq.is_limit_error(OK, "> " + c, "", 0) is False)
    check(f"1 a CLI message inside an answer is an answer: {c!r}", bq.is_limit_error({}, "The CLI printed: " + c, "", 0) is False)
    check(f"1 a long answer that starts like the CLI is an answer: {c!r}", bq.is_limit_error({}, c + "\n" + "x" * 400, "", 0) is False)
# a CLI wording this file does not know still counts when the model wrote nothing
check("1 unknown limit wording with zero output tokens", bq.is_limit_error(ZERO, "Usage limit reached for this account; try later", "", 0) is True)
check("1 unknown limit wording with output tokens", bq.is_limit_error(OK, "Usage limit reached for this account; try later", "", 0) is False)
check("1 zero output tokens and no limit words", bq.is_limit_error(ZERO, "", "", 0) is False)
check("1 zero output tokens, short text, no limit words", bq.is_limit_error(ZERO, "OK", "", 0) is False)
for bad in ("0", 0.0, False, None, -1, [], {"n": 0}):
    check(f"1 output_tokens {bad!r} is not zero", bq.is_limit_error({"usage": {"output_tokens": bad}}, ANSWERS[0], "", 0) is False)
check("1 usage that is not a dict", bq.is_limit_error({"usage": "output_tokens=0"}, ANSWERS[2], "", 0) is False)
check("1 no answer text at all", bq.is_limit_error({}, None, "", 0) is False)
# a research run that wrote its report: never a limit, whatever its answer and token count
for c in CLI[:2] + ANSWERS:
    check(f"1 research with report: {c!r}", bq.is_limit_error(ZERO, c, "", 0, report_written=True) is False)
# the err_text of a successful run is not read (an agent's tool output may quote anything)
check("1 success ignores err_text", bq.is_limit_error(OK, "DONE x", "You've hit your session limit · resets 1am", 0) is False)
# the pre-existing probe of tests/test_bqueue.py, unchanged
check("1 rev-bq-02 probe kept", bq.is_limit_error({}, "You've hit your session limit · resets 1am (Europe/Stockholm)", "", 0) is True)

# ---- (2) failed runs: unchanged ----
check("2 structured rate_limit", bq.is_limit_error({"is_error": True, "api_error_type": "rate_limit_error"}, "", "", 1) is True)
check("2 structured usage_limit", bq.is_limit_error({"is_error": True, "subtype": "usage_limit"}, "", "", 1) is True)
check("2 overloaded is not a limit", bq.is_limit_error({"is_error": True, "api_error_type": "overloaded_error"}, "", "", 1) is False)
check("2 failed run about rate limits", bq.is_limit_error({"is_error": True}, "rate limit backoff test failed: too many requests 429", "", 124) is False)
check("2 failed run with a CLI message", bq.is_limit_error({"is_error": True}, CLI[2], "", 1) is True)
check("2 failed run, status 429 in stderr", bq.is_limit_error({}, "", '{"status": 429}', 1) is True)
check("2 failed run, quoted rate_limit_error", bq.is_limit_error({"is_error": True}, ANSWERS[2], "", 1) is True)   # as before
check("2 a report never hides a failed run's limit", bq.is_limit_error({"is_error": True, "api_error_type": "rate_limit_error"}, "", "", 1, report_written=True) is True)

# ---- (3) parse_reset ----
now = time.time()
def utc(e): return datetime.datetime.fromtimestamp(e, datetime.timezone.utc)
def at_utc(t, hh, mm=0):
    e = bq.parse_reset(t)
    return e is not None and now < e <= now + 86401 and (utc(e).hour, utc(e).minute) == (hh, mm)
check("3 local zone is not UTC here", datetime.datetime.now().astimezone().utcoffset() != datetime.timedelta(0))
check("3 the rn1-003 answer: 00:00 UTC", at_utc(ANSWERS[0], 0))
for t, hm in (("resets at 00:00 UTC", (0, 0)), ("resets at 00:00 utc.", (0, 0)), ("resets at 00:00Z", (0, 0)), ("resets 00:00 GMT", (0, 0)),
              ("resets at 23:59 UTC", (23, 59)), ("resets 7am UTC", (7, 0)), ("resets 7:30pm GMT", (19, 30)), ("resets 7am (UTC)", (7, 0)),
              ("resets at 09:30 UTC+2", (7, 30)), ("resets at 09:30 UTC+02:00", (7, 30)), ("resets 1am GMT-5", (6, 0)),
              ("resets at 09:30 (UTC+2)", (7, 30)), ("resets at 06:00 (GMT)", (6, 0))):
    check(f"3 {t!r} is {hm} UTC", at_utc(t, *hm))
e = bq.parse_reset("resets tomorrow at 00:00 UTC")
check("3 tomorrow at 00:00 UTC is the next UTC date", e is not None and (utc(e).hour, utc(e).minute) == (0, 0)
      and utc(e).date() == utc(now).date() + datetime.timedelta(days=1))
e = bq.parse_reset("resets Dec 10, 7am UTC")
check("3 a dated reset in UTC", e is not None and (utc(e).month, utc(e).day, utc(e).hour) == (12, 10, 7) and now < e < now + 367 * 86400)
for t in ("resets at 00:00 UTC+99", "resets at 00:00 UTCfoo", "resets at 00:00 (UTC+abc)", "resets 7am GMT+15", "resets at 00:00 UTC+2:75"):
    check(f"3 unreadable UTC form is None: {t!r}", bq.parse_reset(t) is None)
# no zone, or a named one: as before
e = bq.parse_reset("resets at 07:00")
check("3 no zone is local time", e is not None and datetime.datetime.fromtimestamp(e).hour == 7 and now < e <= now + 86400 + 1)
e = bq.parse_reset("resets at 07:00 Zürich")
check("3 a word starting with Z is not Zulu", e is not None and datetime.datetime.fromtimestamp(e).hour == 7)
e = bq.parse_reset("resets 1am (Europe/Stockholm)")
check("3 named zone kept", e is not None and datetime.datetime.fromtimestamp(e, bq.ZoneInfo("Europe/Stockholm")).hour == 1)
check("3 relative form kept", abs((bq.parse_reset("resets in 1h 15m") or 0) - (time.time() + 4500)) < 5)
check("3 epoch form kept", bq.parse_reset("Claude AI usage limit reached|1765400000") == 1765400000.0)
check("3 no time is None", bq.parse_reset("no time here") is None)

# ---- (4) the run_agent loop, fake agent result ----
REAL_DRY = bq.dry_agent
def reset_state():
    for n in os.listdir(bq.P("state")):
        p = bq.P("state", n); shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    shutil.rmtree(bq.P("costs"), ignore_errors=True)
def run(id, role, result, usage_out, report=None, report_age=None):
    """One dry agent call; its result is `result`, with rc 0 and is_error false. For research, `report` text is written to the
    report file first; `report_age` seconds backdates it (a report from an earlier run)."""
    reset_state(); bq.reload_settings()
    rp = bq.report_path(id) if role == "research" else None
    if rp:
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        if os.path.exists(rp): os.remove(rp)
    def fake(i, r, json_out, attempt):
        if rp and report is not None:
            open(rp, "w").write(report)
            if report_age: os.utime(rp, (time.time() - report_age,) * 2)
        json.dump({"is_error": False, "result": result, "total_cost_usd": 0.01,
                   "usage": {"input_tokens": 900, "output_tokens": usage_out}}, open(json_out, "w"))
        return 0
    bq.dry_agent = fake
    w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
    try: return bq.run_agent(id, role, bq.resolve_model("opus"), w, "do it", "implement" if role != "research" else "research", "resume", report=rp)
    finally: bq.dry_agent = REAL_DRY
def costs(id): return [r for r in bq.read_costs() if r["item"] == id]
for n, a in enumerate(ANSWERS):
    for role in ("implement", "research"):
        id = f"lm-ans{n}-{role}"
        ok, text = run(id, role, a, 37)
        check(f"4 {role} answer {a!r} finishes", ok is True and text == a)
        check(f"4 {role} answer {a!r} pauses no pool", bq.pause_until("claude") == 0.0 and bq.pause_until("fable") == 0.0)
        check(f"4 {role} answer {a!r} is not rate-limited", bq.status(id) != "rate-limited")
        check(f"4 {role} answer {a!r} is booked as spend", len(costs(id)) == 1)
t0 = time.time()
ok, text = run("lm-cli", "implement", CLI[0], 0)
check("4 the real CLI message with zero output tokens pauses", ok is False and bq.pause_until("claude") > t0)
check("4 ...as rate-limited", bq.status("lm-cli") == "rate-limited")
check("4 ...with no cost row", costs("lm-cli") == [])
ok, text = run("lm-zero", "implement", "rate_limit_error (429)", 0)
check("4 zero output tokens with limit words pauses", ok is False and bq.pause_until("claude") > t0)
REPORT = "# Report\n" + "Jupiter rate limits.\n" * 30
ok, text = run("lm-res", "research", CLI[0], 0, report=REPORT)
check("4 research that wrote its report never pauses", ok is True and bq.pause_until("claude") == 0.0 and bq.status("lm-res") != "rate-limited")
ok, text = run("lm-res-old", "research", CLI[0], 0, report=REPORT, report_age=3600)
check("4 a report from an earlier run does not hide a real limit", ok is False and bq.pause_until("claude") > t0)
ok, text = run("lm-res-tiny", "research", CLI[0], 0, report="# stub\n")
check("4 a stub report (200 bytes or less) does not hide a real limit", ok is False and bq.pause_until("claude") > t0)
# the report rule: a plain file over 200 bytes, written since the run began (a link never counts)
rp = os.path.join(HOME, "tmp", "r.md"); open(rp, "w").write(REPORT)
check("4 report_written plain file", bq.report_written(rp) and bq.report_written(rp, since=time.time() - 1))
check("4 report_written not before since", not bq.report_written(rp, since=time.time() + 60))
os.symlink(rp, rp + ".lnk")
check("4 report_written refuses a link", not bq.report_written(rp + ".lnk"))
check("4 report_written missing or empty path", not bq.report_written(rp + ".none") and not bq.report_written(None) and not bq.report_written(""))

shutil.rmtree(HOME, ignore_errors=True)
if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("all probes pass")
