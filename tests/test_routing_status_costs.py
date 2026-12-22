"""queue-03-routing-status-costs (research-12 F2, F4, F7, F8; owner 8 Dec 19:10). Run: python3 -I tests/test_routing_status_costs.py

Dry runs in a scratch BQ_HOME (BQ_DRY=1: stub agents, no network, no gh, nothing pushed).
 (1) routing: MONEY_RE reads the declared areas only, never the title; the optional review_model column (12th) is read when
     present, only adds a reviewer (it runs first) and never replaces or drops one (Argon, the item's own Claude reviewer, Argon
     plus Opus on money items, the second_review copy of the implementing model, the M10 Fable seat), and `bqueue add` refuses
     an unknown key;
 (2) a reviewer whose pool is paused does not stall the other reviewers (it runs last), and while it waits the item shows the
     phase, the reviewer and the waiting reason in STATUS.md and `bqueue status`; every non-terminal status shows a phase;
 (3) costs/all.tsv: no row for a usage-limit error; the effective model and effort (Fable->Opus fallback, the claude wrapper's
     xhigh->high clamp, an xhigh boost, the OpenCode variant) and the pool are recorded; an old ledger's header is upgraded in
     place; `bqueue costs` prints per-item and per-pool totals and counts OpenCode rows as unpriced."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, time, threading, io, contextlib, types
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqq03-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_FAKE_RESET_SECONDS="1")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def row(id, model="simple", areas="docs/x/", title="t", review_model=None):
    f = [id, "r", "@trunk", model, "p.md", areas, "-", f"queue({id}): x", title, "-", "-"] + ([review_model] if review_model else [])
    return "\t".join(f)
def write_queue(lines):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join(l + "\n" for l in lines))
def item(id, **kw):
    write_queue([row(id, **kw)])
    return next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == id)
def revs(it):
    return [r["model"] for r in bq.reviewers_for(it, bq.resolve_model(it["model"]))]
ARGON, OPUS = bq.resolve_model(bq.resolve_model("simple").get("review", "go-review"))["model"], "opus"   # Master Scaling Plan 22 Dec 2026: astra-review (was go-review/Argon)

# ---- (1) routing ----
x = item("rt-title", title="money-curve-011 execution-017 wallet key fees")
check("1 title with money words no longer routes an OpenCode docs item to Opus", revs(x) == [ARGON])
x = item("rt-prot", areas="docs/audit/protected-changes.md")
check("1 protected-changes area keeps Argon plus Opus", revs(x) == [ARGON, OPUS])
x = item("rt-runner", areas="bqueue.py,tests/")
check("1 runner files (bqueue.py) keep Argon plus Opus", revs(x) == [ARGON, OPUS])
for kw in ("wallet", "ledger", "curve", "execution", "signing", "authority", "settlement", "fees", "on-chain", "auth", "key", "treasury",
           "escrow", "secret", ".gitignore", "orders/", "pumpswap", "pumpfun", "frontier-", "packages/launch/", "packages/rewards/", "claims"):
    check(f"1 keyword {kw} still matches in areas", bq.money_areas({"areas": f"docs/{kw}/x"}) or bq.money_areas({"areas": kw}))
check("1 money_areas ignores the title", not bq.money_areas({"areas": "docs/x/", "title": "wallet ledger curve"}))
x = item("rt-col11")
check("1 an 11-column row reads review_model as '-'", x["review_model"] == "-")
x = item("rt-over", review_model="opus")
check("1 the 12th column is read as review_model", x["review_model"] == "opus")
check("1 review_model adds a first reviewer to a non-money item and keeps Argon", revs(x) == [OPUS, ARGON])
x = item("rt-over-money", areas="docs/audit/protected-changes.md", review_model="opus")
check("1 review_model never drops Argon or Opus from a money OpenCode item", revs(x) == [ARGON, OPUS])
x = item("rt-over-claude", model="opus", review_model="fable")
check("1 review_model on a Claude item adds the reviewer and keeps the item's own", revs(x) == ["fable", OPUS])
# queue-03 review round 0: a weaker review_model must never downgrade a review gate
MM = bq.resolve_model("simple")["model"]
x = item("rt-down-docs", review_model="simple")
check("1 (c) review_model=simple on an OpenCode docs item keeps its primary reviewer (astra-review since 22 Dec 2026)", revs(x) == [MM, ARGON] and ARGON == "gpt-6.3-astra")
x = item("rt-down-runner", model="opus", areas="bqueue.py,guard/,settings.json", review_model="simple")
check("1 review_model=simple on an Opus runner/guard item keeps the Opus review", revs(x) == [MM, OPUS])
x = item("rt-down-guard", model="opus", areas="guard/gh.v2", review_model="go-review")
check("1 review_model=go-review on an Opus guard item keeps the Opus review", revs(x) == [bq.resolve_model("go-review")["model"], OPUS])
saved = dict(bq.SETTINGS)
try:
    bq.SETTINGS.update(review_same_model=True, second_review={"rt-down-vault*": "fable"})
    x = item("rt-down-vault", model="opus", areas="programs/vault/", review_model="simple")
    check("1 (a) review_same_model + second_review: the copy is the implementing model's reviewer, not the override",
          revs(x) == [MM, OPUS, OPUS])
    bq.SETTINGS.pop("review_same_model")
    bq.SETTINGS["second_review"] = {}
    x = item("rt-down-vault-m10", model="opus", areas="programs/vault/", review_model="simple")
    r = revs(x)
    check("1 (b) M10 on: review_model=simple keeps the Opus review and the Fable seat", r[:2] == [MM, OPUS] and "fable" in r)
finally:
    bq.SETTINGS.clear(); bq.SETTINGS.update(saved)
x = item("rt-over-bad", review_model="nope")
check("1 an unknown review_model (edited by hand) falls back to the default reviewer", revs(x) == [ARGON])
errs, _ = bq.validate_rows([dict(bq.parse_tsv(bq.QUEUE_TSV)[0], _line=1)], set(), home)
check("1 bqueue add refuses an unknown review_model", any("unknown review_model nope" in e for e in errs))
x = item("rt-over-ok", review_model="opus")
errs, _ = bq.validate_rows([x], set(), home)
check("1 bqueue add accepts a known review_model", not errs)
errs, _ = bq.validate_rows([dict(x, review_model="sonnet")], set(), home)
check("1 bqueue add refuses review_model sonnet", any("sonnet" in e for e in errs))

# ---- (2) paused reviewer pool: order, waiting reason and phase in the status ----
op, ag = bq.resolve_model("opus"), bq.resolve_model("go-review")
check("2 nothing paused: reviewer order kept", bq.review_order([op, ag]) == [0, 1])
bq.set_pause(time.time() + 3600, "claude")
check("2 Claude paused: the Argon reviewer runs first", bq.review_order([op, ag]) == [1, 0])
os.remove(bq.pause_file("claude"))
check("2 OpenCode paused: the Opus reviewer runs first", (bq.set_pause(time.time() + 3600, "opencode"), bq.review_order([ag, op]))[1] == [1, 0])
os.remove(bq.pause_file("opencode"))

ID = "st-oc-money"
write_queue([row(ID, areas="docs/audit/protected-changes.md"), row("st-queued"), row("st-prep"), row("st-done")])
wt = bq.P("dry-wt", ID); os.makedirs(wt, exist_ok=True)
bq.setstatus(ID, "reviewing (opus)")
bq.set_pause(time.time() + 4, "claude")
res = {}
t = threading.Thread(target=lambda: res.update(r=bq.run_agent(ID, "review", op, wt, "review it", "review0-r2", "resume")), daemon=True)
t.start()
deadline = time.time() + 3
while time.time() < deadline and not bq.sget(ID, "waiting"): time.sleep(0.1)
w = bq.sget(ID, "waiting") or ""
check("2 the waiting reason is recorded while the reviewer's pool is paused", w.startswith("review round 0, reviewer 2: claude usage limit until"))
check("2 the reason says the implementer is in the other pool", "implementer is in the opencode pool" in w)
check("2 the phase names the reviewer and its model", (bq.sget(ID, "phase") or "").startswith("review round 0, reviewer 2 on opus (high, claude pool)"))
bq.sset("st-queued", "waiting", "waiting for docs-x to finish")
bq.setstatus("st-prep", "preparing")
bq.setstatus("st-done", "done", "clean after review round 0")
bq.render_status(bq.parse_tsv(bq.QUEUE_TSV), None, {}, (0, 10, 0, 10))
md = open(bq.P("STATUS.md")).read()
line = next((l for l in md.splitlines() if l.startswith(f"| {ID} |")), "")
check("2 STATUS.md shows phase, reviewer and waiting reason of a reviewing item",
      "phase: review round 0, reviewer 2 on opus" in line and "WAITING: review round 0, reviewer 2: claude usage limit" in line)
check("2 STATUS.md shows a phase for a non-terminal item with no agent", "phase: preparing (no agent running)" in next((l for l in md.splitlines() if l.startswith("| st-prep |")), ""))
check("2 STATUS.md keeps the queued waiting reason", "waiting for docs-x to finish" in next((l for l in md.splitlines() if l.startswith("| st-queued |")), ""))
check("2 STATUS.md keeps the terminal note", "clean after review round 0" in next((l for l in md.splitlines() if l.startswith("| st-done |")), ""))
out = io.StringIO()
with contextlib.redirect_stdout(out): bq.cmd_status(types.SimpleNamespace())
o = out.getvalue()
check("2 bqueue status lists the in-progress item with phase and waiting reason live",
      f"- {ID} [reviewing (opus)]: phase: review round 0, reviewer 2 on opus" in o and "WAITING: review round 0, reviewer 2: claude usage limit" in o)
check("2 bqueue status lists a preparing item", "- st-prep [preparing]: phase: preparing (no agent running)" in o)
t.join(15)
check("2 the paused reviewer still runs after the pause", not t.is_alive() and res.get("r", (False,))[0])
check("2 waiting reason and phase are cleared when the call ends", not bq.sget(ID, "waiting") and bq.sget(ID, "phase") is None)

# ---- (3) costs ----
CF = bq.P("costs", "all.tsv")
def cost_rows(): return bq.read_costs()
def go(id, runner, tag="implement"):
    write_queue([row(id, model=runner.get("key", "opus"))])
    w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
    return bq.run_agent(id, "implement", runner, w, "do it", tag, "resume")
os.makedirs(bq.P("costs"), exist_ok=True)
open(CF, "w").write("time\titem\tphase\tmodel\tinput\toutput\tcache_read\tcost_usd\n"
                    "2026-12-08 00:01 CET\told-a\timplement\topus\t10\t20\t0\t1.25\n"
                    "2026-12-08 00:02 CET\told-b\timplement\topencode-go/minimax-m4\t5\t6\t\t\n")
ok = go("cost-rl-a", bq.resolve_model("opus"))
rows = [r for r in cost_rows() if r["item"] == "cost-rl-a"]
check("3 a limit error then a success: one row only (the limit error is not booked)", ok[0] and len(rows) == 1)
check("3 header upgraded in place, old rows kept", open(CF).readline().rstrip("\n").split("\t") == bq.COST_COLS
      and [r["item"] for r in cost_rows()][:2] == ["old-a", "old-b"])
check("3 old rows get the pool from the model", [r["pool"] for r in cost_rows()][:2] == ["claude", "opencode"])
check("3 a Claude row records effort and pool", rows and rows[0]["effort"] == "high" and rows[0]["pool"] == "claude" and rows[0]["model"] == "opus")
bq.set_pause(time.time() + 3600, "fable")
go("cost-fable", bq.resolve_model("fable"))
os.remove(bq.pause_file("fable"))
r = [r for r in cost_rows() if r["item"] == "cost-fable"]
check("3 the Fable->Opus fallback is recorded as the model and effort that ran", r and r[0]["model"] == "opus (fable fallback)" and r[0]["effort"] == "high")
go("cost-xhigh", bq.resolve_model("claude:opus"))
r = [r for r in cost_rows() if r["item"] == "cost-xhigh"]
check("3 xhigh outside a boost is recorded as high (the claude wrapper clamps it)", r and r[0]["effort"] == "high")
bq.SETTINGS["boost"] = {"until": (bq.datetime.datetime.now() + bq.datetime.timedelta(hours=1)).astimezone().isoformat(), "effort": "xhigh"}
go("cost-boost", bq.resolve_model("opus"))
bq.SETTINGS.pop("boost")
r = [r for r in cost_rows() if r["item"] == "cost-boost"]
check("3 an xhigh boost is recorded as xhigh", r and r[0]["effort"] == "xhigh")
check("3 OpenCode effort is the reasoning variant", bq.effective_effort(bq.resolve_model("simple")) == "max" and bq.eff_pool(bq.resolve_model("simple")) == "opencode")
check("3 Haiku runs in its own pool", bq.eff_pool(bq.resolve_model("haiku")) == "haiku")
# bqueue costs
open(CF, "a").write("2026-12-12 01:00 CET\tsum-a\timplement\topus\t100\t200\t0\t1.50\thigh\tclaude\n"
                    "2026-12-12 01:10 CET\tsum-a\treview0\topus\t10\t20\t0\t2.00\thigh\tclaude\n"
                    "2026-12-12 01:20 CET\tsum-a\treview0-r2\topencode-go/gemini-4-argon\t7\t8\t\t\thigh\topencode\n")
def costs(**kw):
    o = io.StringIO()
    with contextlib.redirect_stdout(o): bq.cmd_costs(types.SimpleNamespace(**dict({"item": None, "since": None}, **kw)))
    return o.getvalue()
o = costs()
check("3 bqueue costs prints per-item totals", "## Per item" in o and "sum-a\t3\t1\t3.50\t117\t228\tclaude,opencode" in o and "old-a\t1\t0\t1.25" in o)
check("3 bqueue costs prints per-pool totals", "## Per pool" in o and "\nopencode\t2\t2\t0.00" in o)
check("3 bqueue costs prints a grand total with the unpriced count", "total:" in o and "unpriced" in o)
o = costs(item="sum-a")
check("3 bqueue costs --item filters", "sum-a\t3" in o and "old-a" not in o and "claude\t2\t0\t3.50" in o)
check("3 bqueue costs --since filters", "old-a" not in costs(since="2026-12-12"))
check("3 the costs subcommand is wired", "## Per pool" in subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "costs", "--item", "sum-a"],
      capture_output=True, text=True, env=dict(os.environ)).stdout)

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAILED:\n  " + "\n  ".join(fails)); sys.exit(1)
print("all probes passed")
