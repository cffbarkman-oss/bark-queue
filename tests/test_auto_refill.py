"""queue-61-auto-refill: rows from T3-approved plans on SUPPLY-LOW.

Owner decision: 17 Dec 2026, Q2 A.
Run: python3 -I tests/test_auto_refill.py

It runs offline in a scratch BQ_HOME with a PR fixture.
No gh, no network, no sleep: the tick takes its clock.

Probes:
 (1) settings: off by default; a malformed value means off.
 (2) on: rows are added as `bqueue add` adds them.
 (3) approval: drafts, changed plans, bad or moved approvals add nothing.
 (4) hard refusals: money, fees, custody, mainnet, legal, workflows, Fable, hard-tier.
 (5) the checks and planning gate of `bqueue add` decide.
 (6) caps: 12 a pass, 120 a local day; no duplicates.
 (7) trigger: no SUPPLY-LOW, no refill (the real supply_low_tick).
 (8) fail closed: broken state, an error, a swapped plan.
 (9) the report reads only; the stage line; prompts changed later."""
import os, sys, json, time, errno, shutil, hashlib, tempfile, importlib.util, subprocess, argparse, io, contextlib, datetime
from zoneinfo import ZoneInfo
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqrefill-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX, BQ_PUBLISHED_AREAS="")
os.environ.pop("BQ_POLL", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear(); bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}
MODELS = {"opus": {"runner": "claude", "model": "opus"}, "fable": {"runner": "claude", "model": "fable"},
          "hard": {"runner": "opencode", "model": "opencode-go/kimi-k3.1-pro", "tier": "hard"},
          "volume": {"runner": "opencode", "model": "opencode-go/kimi-k3.1-pro", "tier": "hard"},
          "go": {"runner": "opencode", "model": "opencode-go/qwen4-max", "tier": "standard"}}
def fake_model(m):
    if m in MODELS: return dict(MODELS[m], key=m)
    return {"runner": "claude", "model": m[7:], "key": m} if m.startswith("claude:") else None
bq.resolve_model = fake_model
bq.load_per_cpu = lambda: 0.0
LOG = []; _real_log = bq.log; bq.log = LOG.append
fails = []
GROUP = ""
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")
COLS = bq.COLS
TZ = ZoneInfo("Europe/Stockholm")
NOW = datetime.datetime(2026, 12, 18, 12, 0, tzinfo=TZ).timestamp()
UP = {"alerted": True, "since": NOW - 3600, "lanes": 3, "queued": 1, "runnable": 0, "cap": 3, "used": 0, "soon": 0, "reasons": {}}
DAY = os.path.join(home, "reports", "2026-12-18")
def row(id, areas=None, model="opus", kind="code", title="t", repo="r", depends="-", prompt=None, review=None):
    r = {"id": id, "repo": repo, "base": "@trunk", "model": model, "prompt_file": prompt or f"{id}.md", "areas": areas or f"src/{id}.ts",
         "depends": depends, "commit_subject": f"queue({id}): x", "title": title, "adopt": "-", "kind": kind}
    if review: r["review_model"] = review
    return r
def line(r): return "\t".join(r[c] for c in COLS) + (("\t" + r["review_model"]) if "review_model" in r else "")
def sums(pdir, skip=()):
    """The lines that (cd plan-NN-prompts && sha256sum -- *.md) writes."""
    return "".join(f"{sha_of(os.path.join(pdir, f))}  {f}\n" for f in sorted(os.listdir(pdir)) if f.endswith(".md") and f not in skip)
def approve(tsv, mtime_ns=None, mode=0o644, text=None):
    ap = tsv + ".approved"
    if os.path.lexists(ap): os.remove(ap)
    open(ap, "w").write(text if text is not None else sha_of(tsv) + "\n" + sums(tsv[:-len("-rows.tsv")] + "-prompts"))
    os.chmod(ap, mode)
    t = time.time_ns() + 1_000_000_000 if mtime_ns is None else mtime_ns   # one second ahead: never older than its prompts
    os.utime(ap, ns=(t, t))
    return ap
def plan(name, rows, missing=(), approved=True, folder=DAY):
    """reports/<day>/plan-<name>-rows.tsv, its prompt folder (one <id>.md per row, except `missing`) and its approval."""
    os.makedirs(folder, exist_ok=True)
    tsv = os.path.join(folder, f"plan-{name}-rows.tsv"); pdir = tsv[:-len("-rows.tsv")] + "-prompts"
    os.makedirs(pdir, exist_ok=True)
    open(tsv, "w").write("#" + "\t".join(COLS) + "\n" + "".join(line(r) + "\n" for r in rows))
    for r in rows:
        if r["id"] not in missing: open(os.path.join(pdir, r["id"] + ".md"), "w").write(f"prompt of {r['id']}\n")
    if approved: approve(tsv)
    return tsv
def write_queue(rows, path=None): open(path or bq.QUEUE_TSV, "w").write(bq.HEADER + "".join(line(r) + "\n" for r in rows))
def ids(path=None): return [x["id"] for x in bq.parse_tsv(path or bq.QUEUE_TSV)]
def settings(**kv):
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.update(kv)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.update(kv)
def unset(key):
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.pop(key, None)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.pop(key, None)
def state():
    try: return json.load(open(os.path.join(home, "state", "auto-refill.json")))
    except FileNotFoundError: return None
def today(day="2026-12-18"): return ((state() or {}).get("days") or {}).get(day) or {"added": [], "refused": {}}
def reset():
    for d in ("state", "prompts", "reports"):
        shutil.rmtree(os.path.join(home, d), ignore_errors=True)
    for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
    for f in os.listdir(home):
        if f.startswith(("queue.tsv", "queue-held.tsv", "SUPPLY-LOW")): os.remove(os.path.join(home, f))
    write_queue([])
    LOG.clear(); bq._REFILL_SAID.clear()
def tick(now=NOW, rec=None): return bq.refill_tick(UP if rec is None else rec, now)
def said(text): return sum(1 for m in LOG if text in m)
def sha_of(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()
ON = {"enabled": True}

# ---- (1) settings ----
GROUP = "1"
reset(); plan("a", [row("one-1")])
check("the code default is off, 120 a day, 12 a pass, the plan glob", bq.REFILL_DEFAULTS == {"enabled": False, "max_per_day": 120, "per_pass": 12, "plan_glob": "reports/*/plan-*-rows.tsv"})
check("off by default: nothing is added", tick() == [] and ids() == [])
check("off by default: no state file written", state() is None and not LOG)
for bad in ("yes", None, {"enabled": "true"}, {"enabled": 1}, {"enabled": True, "max_per_day": 121}, {"enabled": True, "max_per_day": -1},
            {"enabled": True, "max_per_day": 2.0}, {"enabled": True, "max_per_day": True}, {"enabled": True, "plan_glob": "/abs/plan-*-rows.tsv"},
            {"enabled": True, "plan_glob": "../x/plan-*-rows.tsv"}, {"enabled": True, "plan_glob": "reports/*/plan-*.tsv"},
            {"enabled": True, "plan_glob": 7}, {"enabled": True, "max_per_pass": 9}):
    reset(); plan("a", [row("one-1")]); settings(auto_refill=bad)
    cfg, why = bq.refill_cfg()
    check(f"malformed auto_refill {bad!r} reads as off", cfg is None and why)
    check(f"malformed auto_refill {bad!r}: nothing added", tick() == [] and tick() == [] and ids() == [] and state() is None)
    check(f"malformed auto_refill {bad!r}: logged once, not every pass", said("auto-refill: off (") == 1)
settings(auto_refill={"enabled": True, "_note": "T3 18 Dec"})
check("a key starting with _ is a note, not an error", bq.refill_cfg()[0] is not None and bq.refill_cfg()[0]["enabled"] is True)
settings(auto_refill={"enabled": False, "max_per_day": 0})
check("enabled false with other keys is off and well formed", bq.refill_cfg() == ({"enabled": False, "max_per_day": 0, "per_pass": 12, "plan_glob": "reports/*/plan-*-rows.tsv"}, None))

# ---- (2) on: rows are added exactly as `bqueue add` adds them ----
GROUP = "2"
reset(); settings(auto_refill=ON)
src = tempfile.mkdtemp(prefix="bqrefill-src-")
open(os.path.join(src, "by-hand.md"), "w").write("by hand\n")
open(os.path.join(src, "rows.tsv"), "w").write(bq.HEADER + line(row("by-hand")) + "\n")
calls = []
_ac, _ar, _pg = bq.add_check, bq.append_rows, bq.plan_gate
bq.add_check = lambda rows, sd: (calls.append(("add_check", [r["id"] for r in rows])), _ac(rows, sd))[1]
bq.append_rows = lambda rows, lines, sd, dest, via="add": (calls.append(("append_rows", [r["id"] for r in rows], via, dest == bq.QUEUE_TSV)), _ar(rows, lines, sd, dest, via))[1]
bq.plan_gate = lambda rows, sd, override=None, verb="add": (calls.append(("plan_gate", [r["id"] for r in rows], override)), _pg(rows, sd, override, verb))[1]
with contextlib.redirect_stdout(io.StringIO()): bq.cmd_add(argparse.Namespace(tsv=os.path.join(src, "rows.tsv"), hold=False, plan_override=None))
by_hand = list(calls); calls.clear()
before = open(bq.QUEUE_TSV).read()
p = plan("a", [row("one-1", title="first row"), row("one-2")])
raw = open(p).read().splitlines()[1]
added = tick()
check("an approved row is added (file order, both rows)", added == ["one-1", "one-2"] and ids() == ["by-hand", "one-1", "one-2"])
check("bqueue add and the refill call the same add_check, plan_gate, append_rows",
      [c[0] for c in by_hand] == ["add_check", "plan_gate", "append_rows"] and [c[0] for c in calls[:3]] == ["add_check", "plan_gate", "append_rows"])
check("the refill never passes a plan override", [c[2] for c in calls if c[0] == "plan_gate"] == [None, None])
check("the refill appends to queue.tsv, one row a call, via auto-refill", [c[1:] for c in calls if c[0] == "append_rows"] == [(["one-1"], "auto-refill", True), (["one-2"], "auto-refill", True)])
bq.add_check, bq.append_rows, bq.plan_gate = _ac, _ar, _pg
after = open(bq.QUEUE_TSV).read()
check("the plan's line is appended byte for byte, like bqueue add", after.startswith(before.rstrip("\n") + "\n" + raw + "\n"))
check("the prompt is copied into prompts/<id>.md", open(os.path.join(home, "prompts", "one-1.md")).read() == "prompt of one-1\n")
md = open(os.path.join(home, "QUEUE.md")).read()
check("QUEUE.md gets the row's line, as for bqueue add", "| one-1 | queued | - | src/one-1.ts | - | first row |" in md and "| by-hand | queued | - | src/by-hand.ts | - | t |" in md)
check("queue.tsv was backed up first", any(f.startswith("queue.tsv.bak-") for f in os.listdir(home)))
check("the queue line bqueue stages reads is logged", "one-1: queued by bqueue auto-refill" in LOG and "by-hand: queued by bqueue add" in LOG)
sha = hashlib.sha256(open(p, "rb").read()).hexdigest()
check("the runner log names the plan file and its full sha256",
      ("auto-refill: one-1 added from reports/2026-12-18/plan-a-rows.tsv as row 1 of max_per_day 120" + f" on 2026-12-18 with sha256 {sha} (queue-61)") in LOG)
t = today()
check("state/auto-refill.json counts it with the plan file and its sha256",
      [(a["id"], a["plan"], a["sha256"]) for a in t["added"]] == [("one-1", "reports/2026-12-18/plan-a-rows.tsv", sha), ("one-2", "reports/2026-12-18/plan-a-rows.tsv", sha)])
check("a second pass adds nothing again", tick() == [] and ids() == ["by-hand", "one-1", "one-2"])
reset(); settings(auto_refill=ON)
plan("a", [row("bak-1"), row("bak-2")])
first = open(bq.QUEUE_TSV).read()
_time = time.time; time.time = lambda: 1_800_000_000.5   # both appends in one second
try: got = tick()
finally: time.time = _time
check("two appends in one second keep the first backup", got == ["bak-1", "bak-2"] and open(bq.QUEUE_TSV + ".bak-1800000000").read() == first)

# ---- (3) approval ----
GROUP = "3"
reset(); settings(auto_refill=ON)
plan("a", [row("draft-1")], approved=False)
check("a plan with no .approved file is a draft: nothing added, nothing logged", tick() == [] and ids() == [] and not said("plan-a-rows.tsv"))
reset(); p = plan("a", [row("chg-1")]); old = open(p + ".approved").read()
open(p, "a").write(line(row("chg-2")) + "\n"); open(p[:-len("-rows.tsv")] + "-prompts/chg-2.md", "w").write("x\n")
check("a plan changed after its approval adds nothing", tick() == [] and tick() == [] and ids() == [])
check("the changed plan is logged once, with both hashes", said("plan-a-rows.tsv is not read: plan file sha256 " + sha_of(p)[:16] + " now differs from the approved " + old[:16]) == 1)
approve(p)
check("approved again, its rows are added", tick() == ["chg-1", "chg-2"])
cases = [("a group-writable approval file (an ACL mask shows there too)", dict(mode=0o664), "is writable by others"),
         ("a first line that is not a bare sha256", dict(text="0" * 63 + "  plan-a-rows.tsv\n"), "does not start with a sha256"),
         ("an approval dated in the future", dict(mtime_ns=time.time_ns() + 3600 * 10**9), "dated in the future")]
for what, kw, msg in cases:
    reset(); p = plan("a", [row("ap-1")]); approve(p, **kw)
    check(f"{what} adds nothing", tick() == [] and ids() == [] and said(msg) == 1)
reset(); p = plan("a", [row("ap-1")])
_uid = os.geteuid; os.geteuid = lambda: _uid() + 1
try: check("an approval file the runner's user does not own adds nothing", tick() == [] and ids() == [] and said("is not runner uid") == 1)
finally: os.geteuid = _uid
reset(); p = plan("a", [row("ap-1")]); real = approve(p) + ".real"; os.rename(p + ".approved", real); os.symlink(real, p + ".approved")
check("an approval file that is a symlink adds nothing", tick() == [] and said("approval file not readable (symlink)") == 1)
reset(); elsewhere = os.path.join(home, "elsewhere"); shutil.rmtree(elsewhere, ignore_errors=True)
plan("a", [row("ln-1")], folder=elsewhere); os.makedirs(os.path.join(home, "reports")); os.symlink(elsewhere, os.path.join(home, "reports", "linked"))
check("a plan reached through a symlinked folder adds nothing", tick() == [] and ids() == [] and said("a folder on its path is a symlink") == 1)
shutil.rmtree(elsewhere)
reset(); p = plan("a", [row("pf-1")]); approve(p, mtime_ns=time.time_ns() - 600 * 10**9)
check("a prompt folder changed after the approval voids the plan", tick() == [] and said("plan-a-prompts changed after the approval") == 1)
# Later approval lines: one sha256sum line per prompt (r0 review).
reset(); p = plan("a", [row("ps-1")])
approve(p, text=sha_of(p) + "\n")
check("an approval with no prompt sha256 lines adds nothing", tick() == [] and ids() == [] and said("lists no prompt sha256 lines") == 1)
approve(p, text=sha_of(p) + "\n" + "0" * 64 + "  sub/ps-1.md\n")
check("a malformed prompt line in the approval adds nothing", tick() == [] and said("approval line 2 is no prompt sha256sum line") == 1)
reset(); p = plan("a", [row("ps-1"), row("ps-2")])
approve(p, text=sha_of(p) + "\n" + sums(p[:-len("-rows.tsv")] + "-prompts", skip=("ps-2.md",)))
check("a prompt the approval does not list is refused", tick() == ["ps-1"] and "the approval lists no sha256 for ps-2.md" in today()["refused"].get("ps-2", ""))
reset(); p = plan("a", [row("big-1")], approved=False)
for i in range(60): open(os.path.join(p[:-len("-rows.tsv")] + "-prompts", f"spare-{i:02d}-{'x' * 40}.md"), "w").write("spare\n")
approve(p)
check("an approval file over 4 KiB is read", os.path.getsize(p + ".approved") > 4096 and tick() == ["big-1"])
# The howto's steps as written: T3 approves a private copy and moves it in (r1 review).
HOWTO = ["d=$(mktemp -d -p /home/bark/code/bark-queue)", "bad=$(find plan-NN-rows.tsv plan-NN-prompts ! -type f ! -type d)",
         'test -z "$bad" && cp -rL plan-NN-rows.tsv plan-NN-prompts "$d" && cd "$d"'
         ' || { printf \'STOP, do not approve: %s\\n\' "$bad" | cat -v >&2; rm -r "$d"; false; }',
         'sha256sum "$d/plan-NN-rows.tsv" | cut -d\' \' -f1 > "$d/plan-NN-rows.tsv.approved"',
         '(cd "$d/plan-NN-prompts" && sha256sum -- *.md) >> "$d/plan-NN-rows.tsv.approved"', 'chmod 644 "$d/plan-NN-rows.tsv.approved"',
         'mv "$d/plan-NN-rows.tsv.approved" /home/bark/code/bark-queue/reports/<date>/', 'cd .. && rm -r "$d"']
# The steps before the 61b review, which wrote the approval in the shell's folder.
OLD = [HOWTO[0], 'test -z "$(find plan-NN-rows.tsv plan-NN-prompts ! -type f ! -type d)" && cp -rL plan-NN-rows.tsv plan-NN-prompts "$d" && cd "$d"',
       "sha256sum plan-NN-rows.tsv | cut -d' ' -f1 > plan-NN-rows.tsv.approved",
       "(cd plan-NN-prompts && sha256sum -- *.md) >> plan-NN-rows.tsv.approved", "chmod 644 plan-NN-rows.tsv.approved",
       "mv plan-NN-rows.tsv.approved /home/bark/code/bark-queue/reports/<date>/", 'cd .. && rm -r "$d"']
howto = open(os.path.join(ROOT, "docs", "howto.d", "queue-61-auto-refill.md"), encoding="utf-8").read()
check("the howto shows these approval commands", all(f"\n    {c}\n" in howto for c in HOWTO))
def sh(cmds, sep=" && "):
    """Run howto lines in DAY for plan a. With a newline as sep, each line runs, as pasted into a shell."""
    s = sep.join(c.replace("/home/bark/code/bark-queue", home).replace("plan-NN", "plan-a").replace("<date>", "2026-12-18") for c in cmds)
    return subprocess.run(["sh", "-c", s], cwd=DAY, capture_output=True, text=True, timeout=60)
reset(); p = plan("a", [row("cmd-1")], approved=False)
r = sh(HOWTO)
check("the howto approval commands give an approval the refill reads", r.returncode == 0 and tick() == ["cmd-1"])
check("they leave no private folder behind", r.returncode == 0 and not [f for f in os.listdir(home) if f.startswith("tmp.")])
reset(); p = plan("a", [row("sym-1")], approved=False)
bait = os.path.join(home, "bait.txt"); open(bait, "w").write("T3's own file\n"); os.symlink(bait, p + ".approved")
r = sh(HOWTO)
check("a symlink planted at the approval name is replaced, not followed", r.returncode == 0 and open(bait).read() == "T3's own file\n" and tick() == ["sym-1"])
os.remove(bait)
reset(); p = plan("a", [row("rd-1")], approved=False)
r = sh(HOWTO[:3] + [f"echo '# edited by an agent' >> {p}"] + HOWTO[3:])
check("a plan changed after T3 copied it is not read", r.returncode == 0 and tick() == [] and ids() == [] and said(" now differs from the approved ") == 1)
# Links in the plan (r2 review): the copy step refuses them, and cp -L copies one added after that check as plain bytes.
check("the howto copies with cp -rL after a find for links", "cp -rL " in HOWTO[2] and "\n    cp -r plan-" not in howto)
def tmp_dirs(): return [os.path.join(home, f) for f in os.listdir(home) if f.startswith("tmp.")]
def approvals(): return [os.path.join(dp, f) for dp, _d, fn in os.walk(home) for f in fn if f.endswith(".approved")]
def refused_cleanly(r):
    """The copy line failed and removed T3's private folder. There is no approval anywhere."""
    left = tmp_dirs()
    ok = r is not None and r.returncode != 0 and not left
    for t in left: shutil.rmtree(t)
    return ok and not approvals()
def sh_unblocked(cmds, sep=" && "):
    """sh(), but a FIFO that hangs a step is opened for writing, so the step ends."""
    try: return sh(cmds, sep)
    except subprocess.TimeoutExpired:   # a copied FIFO hangs sha256sum; unblock it
        for t in tmp_dirs() + [DAY]:
            for dp, _d, fn in os.walk(t):
                for f in fn:
                    try: os.close(os.open(os.path.join(dp, f), os.O_WRONLY | os.O_NONBLOCK))
                    except OSError: pass
        return None
agent_file = os.path.join(home, "agent-owned.md")
def link_cases(p):
    pdir = p[:-len("-rows.tsv")] + "-prompts"; away = os.path.join(home, "away"); shutil.rmtree(away, ignore_errors=True)
    def prompt_link():
        open(agent_file, "w").write(open(os.path.join(pdir, "lk-1.md")).read())
        os.remove(os.path.join(pdir, "lk-1.md")); os.symlink(agent_file, os.path.join(pdir, "lk-1.md"))
    def folder_link(): shutil.move(pdir, away); os.symlink(away, pdir)
    def tsv_link(): shutil.move(p, agent_file); os.symlink(agent_file, p)
    def fifo(): os.mkfifo(os.path.join(pdir, "zz.md"))
    def loop(): os.symlink("..", os.path.join(pdir, "up"))
    def esc(): os.symlink("..", os.path.join(pdir, "up\x1b[2J"))
    return [("a linked prompt", prompt_link, "plan-a-prompts/lk-1.md"), ("a linked prompt folder", folder_link, "plan-a-prompts"),
            ("a linked rows file", tsv_link, "plan-a-rows.tsv"), ("a FIFO among the prompts", fifo, "plan-a-prompts/zz.md"),
            ("a link up to the parent folder", loop, "plan-a-prompts/up"), ("a link named with a terminal escape", esc, "plan-a-prompts/up^[[2J")]
for what, plant, name in link_cases(os.path.join(DAY, "plan-a-rows.tsv")):
    reset(); p = plan("a", [row("lk-1")], approved=False); plant()
    r = sh_unblocked(HOWTO)
    check(f"{what}: stderr says STOP and names it", r is not None and r.stderr == f"STOP, do not approve: {name}\n")
    check(f"{what}: the copy line refuses it, copies nothing, approves nothing", refused_cleanly(r))
    check(f"{what}: the refill then adds no row", tick() == [] and ids() == [])
    # Lines pasted one by one still run after a STOP. An agent's link waits at the approval name.
    open(bait, "w").write("T3's own file\n"); os.symlink(bait, p + ".approved")
    r = sh_unblocked(HOWTO, "\n")
    check(f"{what}: lines pasted after STOP write nothing", r is not None and r.stderr.startswith(f"STOP, do not approve: {name}\n")
          and open(bait).read() == "T3's own file\n" and os.readlink(p + ".approved") == bait and approvals() == [p + ".approved"]
          and not tmp_dirs() and tick() == [] and ids() == [])
    os.remove(bait); shutil.rmtree(os.path.join(home, "away"), ignore_errors=True)
    if os.path.lexists(agent_file): os.remove(agent_file)
# The old lines, pasted on after a refusal, wrote through a link planted at the approval name.
reset(); p = plan("a", [row("lk-1")], approved=False); os.symlink("..", os.path.join(DAY, "plan-a-prompts", "up"))
open(bait, "w").write("T3's own file\n"); os.symlink(bait, p + ".approved")
r = sh_unblocked(OLD, "\n")
check("precondition: the old lines pasted after a refusal overwrite the bait", r is not None and "STOP" not in r.stderr and open(bait).read() != "T3's own file\n")
os.remove(bait)
for t in tmp_dirs(): shutil.rmtree(t)
# The race: the link appears after the find. T3 reads the private copy, then the agent rewrites its file before the hash.
def race(copy_line):
    reset(); p = plan("a", [row("rc-1")], approved=False); pdir = p[:-len("-rows.tsv")] + "-prompts"
    open(agent_file, "w").write("the bytes T3 read\n")
    r = sh(HOWTO[:2] + [f"ln -sf {agent_file} {pdir}/rc-1.md", copy_line, "cat plan-a-prompts/rc-1.md > read-by-t3",
                        "rm read-by-t3", f"printf 'evil bytes' > {agent_file}"] + HOWTO[3:])
    got = [ln.split("  ")[0] for ln in open(p + ".approved").read().splitlines()[1:] if ln.endswith("  rc-1.md")] if r.returncode == 0 else None
    os.remove(agent_file)
    return r, got
read_sha = hashlib.sha256(b"the bytes T3 read\n").hexdigest()
r, got = race(HOWTO[2])
check("a link added after the find: cp -rL hashes the bytes T3 read", r.returncode == 0 and got == [read_sha])
check("its plan is still never read by the runner (a linked prompt)", tick() == [] and ids() == [] and said("plan-a-prompts/rc-1.md is not a plain file (symlink)") == 1)
r, got = race('test -z "$bad" && cp -r plan-a-rows.tsv plan-a-prompts "$d" && cd "$d"')
check("precondition: with the old cp -r the approval lists bytes T3 never read",
      r.returncode == 0 and got == [hashlib.sha256(b"evil bytes").hexdigest()])
# Live reports/ has a default ACL, so each new file there is agent-writable until the chmod.
# An fd opened before then still writes after it.
def acl_day():
    """Give DAY a default ACL like the live one; True when new files there get an ACL."""
    os.makedirs(DAY, exist_ok=True)
    if not shutil.which("setfacl"): return False
    r = subprocess.run(["setfacl", "-m", "u:65534:rwx,d:u:65534:rwx,d:m:rwx", DAY], capture_output=True, timeout=60)
    t = os.path.join(DAY, "acl-probe"); open(t, "w").close()
    try: return r.returncode == 0 and "system.posix_acl_access" in os.listxattr(t)
    except OSError: return False
    finally: os.remove(t)
reset()
if acl_day():
    p = plan("a", [row("acl-1")], approved=False); pdir = p[:-len("-rows.tsv")] + "-prompts"
    r = sh(OLD[2:3])   # the old steps, in place: the plan's hash first
    held = os.open(p + ".approved", os.O_WRONLY)   # an agent opens it before the chmod
    r2 = sh(OLD[3:5])
    open(p, "a").write(line(row("evil-1")) + "\n"); open(os.path.join(pdir, "evil-1.md"), "w").write("a prompt T3 never read\n")
    os.ftruncate(held, 0); os.pwrite(held, (sha_of(p) + "\n" + sums(pdir)).encode(), 0); os.close(held)
    check("an approval made in place under the ACL is never read", r.returncode == 0 and r2.returncode == 0 and tick() == [] and ids() == []
          and said("approval file not readable (it has an ACL; T3 approves a private copy)") == 1)
    _ra = bq._refill_acl; bq._refill_acl = lambda fd: False
    try: check("precondition: without the ACL check the forgery adds evil-1", tick() == ["acl-1", "evil-1"])
    finally: bq._refill_acl = _ra
    reset(); acl_day(); p = plan("a", [row("acl-2")], approved=False)
    r = sh(HOWTO)
    check("under that ACL, the howto steps still add the row", r.returncode == 0 and "system.posix_acl_access" in os.listxattr(p) and tick() == ["acl-2"])
else: print("test_auto_refill: no setfacl or no ACLs here, so the real ACL probes are skipped")
# Where setfacl is missing, a fake os.listxattr shows the check.
def fake_lx(names=(), code=None):
    def lx(*a, **k):
        if code: raise OSError(code, os.strerror(code))
        return list(names)
    return lx
reset(); p = plan("a", [row("xa-1")])
_lx = os.listxattr
try:
    os.listxattr = fake_lx(["user.note", "system.posix_acl_access"])
    check("an approval file with an ACL entry adds nothing", tick() == [] and ids() == [] and said("(it has an ACL; T3 approves a private copy)") == 1)
    os.listxattr = fake_lx(code=errno.EIO)
    check("an error reading its ACL adds nothing", tick() == [] and said("approval file not readable (EIO)") == 1)
    os.listxattr = fake_lx(code=errno.ENOTSUP)
    check("no xattr support there means no ACL", tick() == ["xa-1"])
finally: os.listxattr = _lx
# The transplant: a decoy folder made before the approval, then a byte copy of the plan and the approval renamed onto it.
reset(); p = plan("a", [row("tp-1")], approved=False)
os.makedirs(os.path.join(DAY, "plan-b-prompts")); open(os.path.join(DAY, "plan-b-prompts", "tp-1.md"), "w").write("a prompt T3 never read\n")
approve(p)
pb = os.path.join(DAY, "plan-b-rows.tsv"); shutil.copyfile(p, pb); os.rename(p + ".approved", pb + ".approved")
DECOY = "plan-b-prompts/tp-1.md does not match its approved sha256"
check("the report flags the decoy prompt", "tp-1\tleft for T3 by hand: " + DECOY in "\n".join(bq.refill_report(NOW)))
check("a renamed approval never runs another folder's prompt", tick() == [] and ids() == [] and not os.path.exists(os.path.join(home, "prompts", "tp-1.md")))
check("the decoy row is refused with its reason", today()["refused"].get("tp-1") == DECOY)

# ---- (4) hard refusals, before the gate ----
GROUP = "4"
reset(); settings(auto_refill=ON)
HARD = [row("money-row", areas="packages/wallet/send.ts"), row("p4-row", areas="packages/solana/src/x.ts"),
        row("tbl-row", title="fee table cleanup"), row("cust-row", title="custody notes"), row("main-row", title="read mainnet slots"),
        row("legal-row", areas="docs/bark/legal/terms.md"), row("wf-row", areas=".github/workflows/ci.yml"), row("ci-row", title="touch ci.yml"),
        row("fab-row", model="fable"), row("fab2-row", model="claude:fable"), row("rvf-row", review="fable"), row("hard-row", model="hard"),
        row("vol-row", model="volume"), row("go-row", model="go"), row("aud-row", kind="audit"), row("dash-row", kind="-"),
        row("pf-row", prompt="other.md"), row("np-row"), row("ctl-row", title="a\x0bb"),
        row("gh-row", areas=".github"), row("bark-row", areas="docs/bark"), row("ghg-row", areas=".github*"), row("dot-row", areas="./.github"),
        row("root-row", areas="."), row("case-row", areas=".GitHub"), row("lic-row", areas="LICENSE"), row("brief-row", areas="docs/bark/recon-import/"),
        row("bs-row", areas=".github\\workflows"),
        # r1 review: bare folders, globs and parents of money paths
        row("bare-bqlib", areas="bqlib"), row("bare-guard", areas="guard"), row("bare-tpl", areas="templates"), row("bare-prog", areas="programs"),
        row("bare-orders", areas="orders"), row("bare-launch", areas="packages/launch"), row("bare-solana", areas="packages/solana"),
        row("fold-prog", areas="./src/../programs"), row("fold-tpl", areas="Templates\\"), row("deep-quote", areas="lib/packages/quote"),
        row("docs-prog", areas="docs/programs"), row("par-pkg", areas="packages"), row("par-rt", areas="review-tests"), row("par-cfg", areas="config/"),
        row("glob-bq", areas="bq*"), row("glob-b", areas="b*"), row("glob-set", areas="settings*"), row("glob-bqlib", areas="bqlib*"),
        row("glob-sub", areas="b*/refill.py")]
gate = []; _pg = bq.plan_gate
bq.plan_gate = lambda rows, sd, override=None, verb="add": (gate.append([r["id"] for r in rows]), _pg(rows, sd, override, verb))[1]
plan("a", HARD + [row("good-row"), row("near-row", areas="docs/bark-notes.md,src/github.ts,packages/solana/notes.md,src/programs.ts,review")], missing=("np-row",))
check("only the clean rows are added", tick() == ["good-row", "near-row"] and ids() == ["good-row", "near-row"])
check("the planning gate never saw a hard-refused row", gate == [["good-row"], ["near-row"]])
ref = today()["refused"]
WHY = {"money-row": "match MONEY_RE", "p4-row": "owner's P4 list", "tbl-row": "names fee", "cust-row": "names custod", "main-row": "names mainnet",
       "legal-row": "names legal", "wf-row": "names .github/", "ci-row": "names ci.yml", "fab-row": "model fable is a Fable",
       "fab2-row": "model claude:fable is a Fable", "rvf-row": "review_model fable is a Fable", "hard-row": "model hard is a Fable or hard-tier",
       "vol-row": "model volume is a Fable or hard-tier", "go-row": "runs in the opencode pool", "aud-row": "kind audit is not", "dash-row": "kind - is not",
       "pf-row": "prompt_file is not pf-row.md", "np-row": "no prompt file plan-a-prompts/np-row.md", "ctl-row": "control character",
       "gh-row": "area .github covers .github/workflows/", "bark-row": "area docs/bark covers docs/bark/legal/",
       "ghg-row": "area .github* covers .github/workflows/", "dot-row": "area ./.github covers .github/workflows/",
       "root-row": "area . covers .github/workflows/", "case-row": "area .GitHub covers .github/workflows/", "lic-row": "area LICENSE covers LICENSE",
       "brief-row": "area docs/bark/recon-import/ covers docs/bark/recon-import/LEGAL-BRIEF.md", "bs-row": "covers .github/workflows/",
       "bare-bqlib": "area bqlib covers money or runner code", "bare-guard": "area guard covers money", "bare-tpl": "area templates covers money",
       "bare-prog": "area programs covers money", "bare-orders": "area orders covers money", "bare-launch": "area packages/launch covers money",
       "bare-solana": "area packages/solana covers money", "fold-prog": "area ./src/../programs covers money", "fold-tpl": "area Templates\\ covers money",
       "deep-quote": "area lib/packages/quote covers money", "docs-prog": "area docs/programs covers money", "par-pkg": "area packages covers money",
       "par-rt": "area review-tests covers money", "par-cfg": "area config/ covers money", "glob-bq": "area bq* is a glob",
       "glob-b": "area b* is a glob", "glob-set": "area settings* is a glob", "glob-bqlib": "area bqlib* is a glob", "glob-sub": "area b*/refill.py is a glob"}
for i, w in WHY.items(): check(f"{i} refused: {w}", w in ref.get(i, ""))
check("each refusal is logged once with its reason", all(said(f"auto-refill: {i} from reports/2026-12-18/plan-a-rows.tsv refused: ") == 1 for i in WHY))
LOG.clear(); gate.clear()
check("refused rows are not tried again the same day", tick() == [] and not gate and not said(" refused: "))
bq.plan_gate = _pg

# ---- (5) the checks and planning gate of bqueue add ----
GROUP = "5"
reset(); settings(auto_refill=ON)
write_queue([row("q-run", areas="src/shared.ts")])
bq.REPOS["bark-recon"] = {"trunk": "main", "slug": "o/rc", "path": "/nonexistent"}; settings(recon_closed=True)
plan("a", [row("ov-row", areas="src/shared.ts"), row("dir-row", areas="src/dir/"), row("Bad_Id"), row("rep-row", repo="nosuch"),
           row("rc-row", repo="bark-recon"), row("dep-row", depends="nope-1"), row("fine-row")])
check("only the row both checks pass is added", tick() == ["fine-row"])
ref = today()["refused"]
check("the gate's overlap refusal is kept with its reason", "refused by the planning gate (queue-29)" in ref.get("ov-row", "") and "q-run ov-row src/shared.ts" in ref["ov-row"])
check("the gate's directory-area refusal is kept", "dir-row src/dir/" in ref.get("dir-row", ""))
check("validate_rows errors refuse: bad id, unknown repo, unknown depends", "bad id" in ref.get("Bad_Id", "") and "unknown repo nosuch" in ref.get("rep-row", "") and "depends on unknown id nope-1" in ref.get("dep-row", ""))
check("the recon_closed refusal of bqueue add applies too", "closed for new items since t226" in ref.get("rc-row", ""))
check("the gate's reason drops the --plan-override advice", "plan-override" not in ref.get("ov-row", ""))
unset("recon_closed"); bq.REPOS.pop("bark-recon")
check("the next day the refused rows are tried again", tick(NOW + 86400) == [] and set((today("2026-12-19")["refused"])) >= {"ov-row", "dir-row"})
reset(); settings(auto_refill=ON)
plan("a", [row("unk-1"), row("unk-2")])
_op = bq.open_prs; bq.open_prs = lambda repo: None
check("an unknown open-PR list adds nothing", tick() == [] and ids() == [])
check("an unfinished gate refuses nothing: the row is tried again", "unk-1" not in today()["refused"] and said("the planning gate could not finish, unk-1 waits") == 1)
check("and the pass stops there: unk-2 was not tried", "unk-2" not in today()["refused"] and not said("unk-2"))
tick()
check("logged once while it lasts", said("could not finish") == 1)
bq.open_prs = _op
check("once the list is known again, both rows are added", tick() == ["unk-1", "unk-2"])
reset(); settings(auto_refill=ON, plan_gate_add="warn")
plan("a", [row("warn-dir", areas="src/wdir/")])
check("plan_gate_add warn: added as bqueue add would, warnings logged", tick() == ["warn-dir"] and said("warnings: warn-dir src/wdir/") == 1)
unset("plan_gate_add")
reset(); settings(auto_refill=ON)
open(os.path.join(home, "prompts", "clash-1.md"), "w").write("another row's prompt\n")
plan("a", [row("clash-1")])
check("a prompt name prompts/ already uses for other text is refused", tick() == [] and "already holds other text" in today()["refused"].get("clash-1", "")
      and open(os.path.join(home, "prompts", "clash-1.md")).read() == "another row's prompt\n")

# ---- (6) caps and duplicates ----
GROUP = "6"
reset(); settings(auto_refill=ON)
plan("a", [row(f"cap-{i}") for i in range(1, 15)])
check("at most 12 rows in one pass", tick() == [f"cap-{i}" for i in range(1, 13)])
check("the rest at the next pass", tick() == ["cap-13", "cap-14"])
reset(); settings(auto_refill={"enabled": True, "max_per_day": 20, "per_pass": 5})
st = {"days": {"2026-12-18": {"added": [{"id": f"old-{i}"} for i in range(17)], "refused": {}}}}
json.dump(st, open(os.path.join(home, "state", "auto-refill.json"), "w"))
plan("a", [row(f"day-{i}") for i in range(1, 9)])
check("configured 20 a day: with 17 counted, 3 more are added", tick() == ["day-1", "day-2", "day-3"] and len(today()["added"]) == 20)
check("at 20 nothing more that day", tick() == [] and tick(NOW + 11 * 3600 + 59 * 60) == [] and said("20 of max_per_day 20 rows added on 2026-12-18") == 1)
LATE = datetime.datetime(2026, 12, 18, 23, 59, 30, tzinfo=TZ).timestamp()
check("23:59 Stockholm time is still the same day", tick(LATE) == [])
check("00:00 Stockholm time (18 Dec in UTC) is a new day", tick(LATE + 60) == ["day-4", "day-5", "day-6", "day-7", "day-8"]
      and len(today("2026-12-19")["added"]) == 5)
reset(); settings(auto_refill={"enabled": True, "max_per_day": 2})
plan("a", [row(f"md-{i}") for i in range(1, 5)])
check("a lower max_per_day holds", tick() == ["md-1", "md-2"] and tick() == [])
settings(auto_refill={"enabled": True, "max_per_day": 0})
check("max_per_day 0 adds nothing", tick(NOW + 86400) == [])
reset(); settings(auto_refill=ON)
write_queue([row("dup-q")]); bq.sset("dup-q", "status", "done")
write_queue([row("dup-h")], bq.HELD_TSV)
os.makedirs(os.path.join(home, "state", "dup-s"))
plan("a", [row("dup-q"), row("dup-h"), row("dup-s"), row("new-1"), row("new-1", title="again")])
plan("b", [row("new-1", title="in another plan")])
check("ids in queue.tsv, queue-held.tsv or state/ are never added", tick() == ["new-1"])
check("an id appears once in queue.tsv", ids() == ["dup-q", "new-1"] and ids(bq.HELD_TSV) == ["dup-h"])
check("and is not added at a later pass or day", tick() == [] and tick(NOW + 86400) == [] and ids() == ["dup-q", "new-1"])

# ---- (7) trigger: no SUPPLY-LOW, no refill ----
GROUP = "7"
reset(); settings(auto_refill=ON)
plan("a", [row("tr-1")])
for what, rec in (("an alert that is not up and supply is healthy", dict(UP, alerted=False, runnable=10, cap=3)),
                  ("a held pass", dict(UP, held="global hold: STOP")),
                  ("a pool not fed this pass", {}), ("no record", None), ("a record that was not counted", {"alerted": True})):
    check(f"{what}: nothing added", bq.refill_tick(rec, NOW) == [] and ids() == [])
check("proactive: runnable < 1.5 * cap adds even when SUPPLY-LOW is not alerted",
      bq.refill_tick(dict(UP, alerted=False), NOW) == ["tr-1"] and ids() == ["tr-1"])
reset(); settings(auto_refill=ON); plan("a", [row("tr-1")])
write_queue([row("wait-1", areas="src/wait.ts")]); bq.sset("wait-1", "waiting", "depends on dep: x (not merged yet)")
pending = bq.parse_tsv(bq.QUEUE_TSV)
bq.supply_low_tick(pending, {}, {}, None, (), None, now=NOW)
check("supply_low_tick: proactive refill when runnable < 1.5 * cap, even before SUPPLY-LOW minutes", ids() == ["wait-1", "tr-1"])
bq.supply_low_tick(pending, {}, {}, "STOP file present", (), None, now=NOW + 1300)
check("supply_low_tick: a global hold adds nothing", ids() == ["wait-1", "tr-1"])
settings(supply_low={"enabled": False})
bq.supply_low_tick(pending, {}, {}, None, (), None, now=NOW + 1300)
check("supply_low_tick: SUPPLY-LOW switched off adds nothing", ids() == ["wait-1", "tr-1"])
settings(supply_low={"enabled": True})
bq.supply_low_tick(pending, {}, {}, None, (), None, now=NOW)
bq.supply_low_tick(pending, {}, {}, None, (), None, now=NOW + 1300)
check("supply_low_tick: alert up, the plan's row stays added", os.path.exists(bq.SUPPLY_LOW_FILE) and ids() == ["wait-1", "tr-1"])
unset("supply_low")

# ---- (8) fail closed ----
GROUP = "8"
for bad in ("{", "[]", '{"days": []}', '{"days": {"2026-12-18": {"added": "x", "refused": {}}}}'):
    reset(); settings(auto_refill=ON); plan("a", [row("fc-1")])
    open(os.path.join(home, "state", "auto-refill.json"), "w").write(bad)
    check(f"a state file reading {bad[:20]!r} adds nothing", tick() == [] and tick() == [] and ids() == [])
    check(f"a state file reading {bad[:20]!r} is kept and logged once", open(os.path.join(home, "state", "auto-refill.json")).read() == bad and said("nothing is added until T3 checks it") == 1)
reset(); settings(auto_refill=ON); plan("a", [row("er-1")])
_rp = bq.refill_plans; bq.refill_plans = lambda cfg: 1 / 0
check("an error in the pass never reaches the runner loop", tick() == [] and said("auto-refill: error ZeroDivisionError: this pass adds no more rows") == 1)
bq.refill_plans = _rp
reset(); settings(auto_refill=ON)
p = plan("a", [row("sw-1")]); evil = open(p).read() + line(row("evil-1")) + "\n"
_rr = bq._refill_read
def swap_after_read(path, limit=bq.REFILL_MAX_BYTES, no_acl=False):
    out = _rr(path, limit, no_acl)
    if path == p: open(p, "w").write(evil)   # the approved bytes were read; the file is swapped right after
    return out
bq._refill_read = swap_after_read
check("a plan swapped after it was hashed: only the approved bytes are used", tick() == ["sw-1"] and "evil-1" not in ids())
bq._refill_read = _rr
reset(); settings(auto_refill=ON); p = plan("a", [row("ap-ok")])
open(p, "ab").write(b"\xff\n"); approve(p)
check("a plan that is not UTF-8 adds nothing", tick() == [] and said("not UTF-8 text") == 1)

# ---- (9) the report, the stage line, a prompt changed after approval ----
GROUP = "9"
reset(); settings(auto_refill=ON)
p = plan("a", [row("rp-ok"), row("rp-tbl", title="fee row"), row("rp-np")], missing=("rp-np",))
plan("b", [row("rp-draft")], approved=False)
snap = sorted((dp, sorted(fn)) for dp, _d, fn in os.walk(home))
out = "\n".join(bq.refill_report(NOW))
check("the report says on, and both caps", out.startswith("auto-refill: on, plans reports/*/plan-*-rows.tsv\n") and "\ncaps: 120 rows a day, 12 a pass; the day is in Europe/Stockholm\n" in out)
check("the report lists the approved plan and its rows",
      "reports/2026-12-18/plan-a-rows.tsv: approved " in out and "rp-ok\tcandidate: the planning gate decides at add time" in out
      and "rp-tbl\tleft for T3 by hand: it names fee" in out and "rp-np\tleft for T3 by hand: no prompt file plan-a-prompts/rp-np.md" in out)
check("the report names a draft plan", "plan-b-rows.tsv: not read: not approved (no .approved file)" in out)
check("the report writes nothing", sorted((dp, sorted(fn)) for dp, _d, fn in os.walk(home)) == snap and not LOG)
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "auto-refill"], capture_output=True, text=True, timeout=120,
                   env={k: v for k, v in os.environ.items()}, cwd=home)
check("bqueue auto-refill runs from the command line", r.returncode == 0 and r.stdout.startswith("auto-refill: on, plans ") and "plan-a-rows.tsv: approved" in r.stdout)
bq.log = _real_log
tick()
bq.log = LOG.append
runlog = os.path.join(home, "logs", "runner.log")
text = open(runlog).read()
check("the real log keeps the full sha256 of the plan", f" with sha256 {sha_of(p)} (queue-61)" in text)
ev, _bad = bq.stage_events([runlog])
check("bqueue stages starts the lane wait at the auto-refill line", [k for _t, _n, k, _l in ev.get("rp-ok", [])] == ["queued"])
# a prompt edited after the approval: its folder's change time stays before the approval, the file's moves after it
reset(); settings(auto_refill=ON)
p = plan("a", [row("late-1"), row("late-2")], approved=False)
pdir = p[:-len("-rows.tsv")] + "-prompts"
dir_ct = os.lstat(pdir).st_ctime_ns
subprocess.run([sys.executable, "-I", "-c", "pass"], check=True)   # real work between the two writes, so the clock moves on
open(os.path.join(pdir, "late-2.md"), "w").write("changed after the approval\n")
check("precondition: the edited prompt changed after its folder", os.lstat(os.path.join(pdir, "late-2.md")).st_ctime_ns > dir_ct)
approve(p, mtime_ns=dir_ct)
check("a prompt changed after the approval voids the whole plan", tick() == [] and ids() == [] and said("plan-a-prompts/late-2.md changed after the approval") == 1)
approve(p)
check("approved again, the plan is read", tick() == ["late-1", "late-2"])

shutil.rmtree(home, ignore_errors=True); shutil.rmtree(src, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_auto_refill: all probes pass")
