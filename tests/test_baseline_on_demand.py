"""queue-50-baseline-on-demand (T3 t321, load t320): the trunk baseline runs only for a requested SHA, newest first.
Run: python3 -I tests/test_baseline_on_demand.py

A scratch BQ_HOME holds the repo's own settings.json (only the baseline root is moved into the scratch folder), a local origin
and agent clone stand in for BLOOM, and a fake sandbox step (tb_run_step) stands in for the bqv unit. Probes:
 (1) settings: the live mode on-demand, every-sha, an unknown mode reads as on-demand, the new defaults;
 (2) dry run on the live settings: no request, no pass, no fetch, no run; `bqueue baseline-plan` says so;
 (3) the inbox name: built, parsed and refused; the helper writes one file per requester and SHA;
 (4) request and dedupe: two requesters give one run at exactly that SHA, one log line and one runs.tsv row naming both;
 (5) newest first: three requested SHAs run newest to oldest;
 (6) exact SHA: an exact request is never dropped nor answered with any other SHA; with --accept-newer it may be, and then the
     answer names it;
 (7) mode switch: every-sha runs the trunk tip without a request, on-demand does not, and back;
 (8) adversarial inbox: a symlinked folder, a symlink entry, junk names, an unknown repo, a future time, a corrupt queue.json;
 (9) refusals and failures: off the trunk, too far behind, expired, setup failure retried then final, withheld once, fetch
     error keeps the requests, an interrupted run is queued again;
 (10) the helper: bounded wait (fake clock), ETA and position, exit codes, every-sha and off answers;
 (11) STATUS.md: today's count only, pending, the unknown-mode note."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, io, contextlib, time
tempfile.tempdir = None   # tests/test_ci_state.py may remove a TMPDIR that tempfile cached (see that file)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8"))
home = tempfile.mkdtemp(prefix="bqbod-")
for d in ("state", "prompts", "logs", "reports"): os.makedirs(os.path.join(home, d))
shutil.copy(os.path.join(ROOT, "models.json"), home)
BROOT = os.path.join(home, "baseline")
def write_settings(extra=None):
    s = json.loads(json.dumps(LIVE)); tb = dict(s.get("trunk_baseline") or {}); tb["root"] = BROOT; tb.update(extra or {})
    s["trunk_baseline"] = tb; json.dump(s, open(os.path.join(home, "settings.json"), "w"))
write_settings()
json.dump({"BLOOM": {"path": "/nonexistent", "slug": "o/BLOOM", "trunk": "main"}, "tbr": {"path": "/nonexistent", "slug": "o/tbr", "trunk": "trunk"}},
          open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS", "BQ_ITEM"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
AG = sys.modules["bqlib.agents"]; CLI = sys.modules["bqlib.cli"]
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []
bq.log = lambda m: LOG.append(m)

# ---- (1) settings ----
c = bq.tb_cfg()
check("1 the repo's settings.json sets mode on-demand", LIVE.get("trunk_baseline", {}).get("mode") == "on-demand" and c["mode"] == "on-demand")
check("1 new defaults", c["request_dir"] == os.path.join(home, "reports", "baseline-requests") and c["request_ttl_s"] == 7200
      and c["max_behind"] == 200 and c["wait_s"] == 300 and c["wait_max_s"] == 1800 and c["eta_default_s"] == 1800 and c["repos"] == ["BLOOM"])
SAVED = dict(bq.SETTINGS["trunk_baseline"])
for raw, want in (("every-sha", "every-sha"), (" Every-SHA ", "every-sha"), ("on-demand", "on-demand"), ("always", "on-demand"), (None, "on-demand"), (7, "on-demand")):
    bq.SETTINGS["trunk_baseline"] = dict(SAVED, mode=raw)
    check(f"1 mode {raw!r} reads as {want}", bq.tb_cfg()["mode"] == want)
bq.SETTINGS["trunk_baseline"] = {k: v for k, v in SAVED.items() if k != "mode"}
check("1 no mode at all is on-demand", bq.tb_cfg()["mode"] == "on-demand")
bq.SETTINGS["trunk_baseline"] = dict(SAVED, wait_s=0)
check("1 wait_s 0 is allowed (one look, no wait)", bq.tb_cfg()["wait_s"] == 0)
bq.SETTINGS["trunk_baseline"] = dict(SAVED)

# ---- (2) dry run on the live settings: nothing starts without a request ----
calls = {"fetch": 0, "compute": 0}
REAL = {k: getattr(AG, k) for k in ("tb_trunk_sha", "tb_compute", "tb_run_step", "tb_repo_path", "tb_worktree", "TB_ROOT")}
def count_fetch(repo): calls["fetch"] += 1; return REAL["tb_trunk_sha"](repo)
def count_compute(repo, sha): calls["compute"] += 1; return REAL["tb_compute"](repo, sha)
bq.tb_trunk_sha = count_fetch; bq.tb_compute = count_compute
bq.DRY = False; bq._IS_RUNNER[0] = True; bq._tb.update(thread=None, last=0.0)
check("2 live settings, empty inbox: the runner tick starts no pass", bq.trunk_baseline_tick() is False and bq._tb["thread"] is None)
bq.trunk_baseline_pass()
check("2 live settings, empty inbox: a direct pass fetches nothing and runs nothing", calls == {"fetch": 0, "compute": 0}
      and not os.path.exists(os.path.join(BROOT, "runs.tsv")))
def cli(*args, env=None):
    e = {k: v for k, v in os.environ.items()}; e.update(env or {})
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py")] + list(args), env=e, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    return r.returncode, r.stdout
rc, out = cli("baseline-plan")
check("2 baseline-plan on the live settings: no request, next start nothing", rc == 0 and "mode on-demand" in out
      and "BLOOM: 0 pending" in out and "next start: nothing: no request (mode on-demand starts no baseline without one)" in out)
check("2 baseline-plan wrote nothing", not os.path.exists(BROOT) and not os.path.exists(bq.tb_cfg()["request_dir"]))

# ---- a local origin and the agent clone; the fake sandbox step ----
T = tempfile.mkdtemp(prefix="bqbod-git-")
ORG, AGENT, BWT = os.path.join(T, "origin"), os.path.join(T, "agent"), os.path.join(T, "bwt", "wt")
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()
os.makedirs(ORG); g(ORG, "init", "-q", "-b", "trunk"); g(ORG, "config", "user.email", "q@x"); g(ORG, "config", "user.name", "q")
def commit(n):
    open(os.path.join(ORG, "f"), "w").write(f"{n}\n"); g(ORG, "add", "f"); g(ORG, "commit", "-q", "-m", f"c{n}"); return g(ORG, "rev-parse", "HEAD")
S = [commit(n) for n in range(1, 6)]   # S[0] oldest .. S[4] the tip
subprocess.run(["git", "clone", "-q", ORG, AGENT], check=True, capture_output=True, stdin=subprocess.DEVNULL)
g(ORG, "checkout", "-q", "-b", "side", S[1]); SIDE = commit("side"); g(ORG, "checkout", "-q", "trunk")   # a commit not on the trunk
bq.tb_repo_path = lambda repo: AGENT; bq.tb_worktree = lambda repo: BWT
STEPS = []; MODE = {"setup": 0, "secret": False}
def fake_step(repo, wt, cmd, timeout):
    raw = cmd.split("; ", 1)[1]; head = g(wt, "rev-parse", "HEAD"); STEPS.append((raw, head))
    if raw == bq.TB_SETUP: return MODE["setup"], "installed\n", ""
    return 0, ("ok\nAPI_KEY=" + "Zq9" * 8 + "x!\n" if MODE["secret"] else "ok\n"), ""
bq.tb_run_step = fake_step
def runs(): return [h for raw, h in STEPS if raw == bq.TB_SETUP]
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"]); write_settings({"repos": ["tbr"]})
c = bq.tb_cfg(); INBOX = c["request_dir"]
def req(sha, by, newer=False, gate="11", repo="tbr"): return bq.tb_request_write(repo, sha, by, newer, gate, bq.tb_cfg())
def q(): return bq.tb_queue_load("tbr", BROOT)
def reset():
    STEPS.clear(); LOG.clear(); calls.update(fetch=0, compute=0)
    for p in (os.path.join(BROOT, "tbr"), os.path.join(BROOT, "runs.tsv"), INBOX):
        if os.path.isdir(p): shutil.rmtree(p)
        elif os.path.lexists(p): os.remove(p)
    bq._tb.update(thread=None, last=0.0); bq._tb["err"].clear()

# ---- (3) the inbox name ----
check("3 the name carries repo, SHA, requester, accept and gate",
      bq.tb_request_name("tbr", S[0], "queue-12", False, "11") == f"tbr@{S[0]}@queue-12@exact@11"
      and bq.tb_request_name("tbr", S[0], "q", True, "commit-scope").endswith("@newer@commit-scope"))
for bad in (("../x", S[0], "a", "g"), ("tbr", S[0][:39], "a", "g"), ("tbr", S[0].upper(), "a", "g"), ("tbr", S[0], "a@b", "g"),
            ("tbr", S[0], "", "g"), ("tbr", S[0], "a", ""), ("tbr", S[0], "a/b", "g"), ("tbr", S[0], "a", "x" * 41)):
    try: bq.tb_request_name(bad[0], bad[1], bad[2], False, bad[3]); ok = False
    except ValueError: ok = True
    check(f"3 refused: {bad[0]!r} {bad[1][:8]} {bad[2]!r} {bad[3][:8]!r}", ok)
check("3 slug turns a gate title into a name", bq.tb_slug("gate 11: commit scope") == "gate-11-commit-scope" and bq.tb_slug("///") == "")
reset()
p1 = req(S[0], "it-a"); p2 = req(S[0], "it-a")
check("3 the same requester asking twice leaves one file", p1 == p2 and os.listdir(INBOX) == [os.path.basename(p1)])

# ---- (4) request and dedupe ----
req(S[2], "it-b"); req(S[2], "it-c", gate="commit-scope"); req(S[2], "it-b")
os.remove(p1)
check("4 a request starts a pass", bq.trunk_baseline_tick() is True); bq._tb["thread"].join(120)
check("4 two requesters, one run, at exactly that SHA", runs() == [S[2]] and all(h == S[2] for _, h in STEPS) and bq.tb_ready("tbr", S[2], BROOT))
check("4 the inbox is emptied", os.listdir(INBOX) == [])
one = [m for m in LOG if m.startswith(f"trunk baseline tbr at {S[2][:12]}: published in ")]
check("4 one log line per baseline names every requester and gate", len(one) == 1 and "requested by it-b, it-c" in one[0]
      and "mode on-demand" in one[0] and "gate(s) on their branch: 11, commit-scope" in one[0])
rows = bq.tb_runs_rows(BROOT)
check("4 runs.tsv: one row with the requesters", len(rows) == 1 and rows[0]["sha"] == S[2] and rows[0]["requested_by"] == "it-b,it-c"
      and rows[0]["outcome"] == "published" and rows[0]["mode"] == "on-demand")
check("4 queue.json: published, nothing pending, 0644", q()["ended"][S[2]]["outcome"] == "published" and not q()["pending"] and not q()["running"]
      and oct(os.stat(bq.tb_queue_path("tbr", BROOT)).st_mode & 0o777) == "0o644")
check("4 the CLI answers done with that folder", CLI.baseline_lookup("tbr", S[2]) == (0, CLI.tb_done_line("tbr", S[2], bq.tb_cfg())))
req(S[2], "it-d"); n = len(STEPS); bq.trunk_baseline_pass()
check("4 a request for a published SHA runs nothing again", len(STEPS) == n and S[2] in q()["ended"] and "it-d" in q()["ended"][S[2]]["by"])
bq._tb.update(last=0.0)
check("4 after that, no work: the tick starts nothing", bq.trunk_baseline_tick() is False)

# ---- (5) newest first ----
reset()
req(S[0], "old"); req(S[3], "new"); req(S[1], "mid")
bq.trunk_baseline_pass()
check("5 three exact requests run newest to oldest", runs() == [S[3], S[1], S[0]])
check("5 each one was published at its own SHA", all(bq.tb_ready("tbr", s, BROOT) for s in (S[3], S[1], S[0])))

# ---- (6) exact SHA and --accept-newer ----
reset()
req(S[0], "acc", newer=True); req(S[1], "strict"); req(S[3], "tipper")
qq = q(); bq.tb_queue_merge("tbr", qq, bq.tb_inbox_take(bq.tb_cfg())["tbr"], time.time(), bq.tb_cfg())   # the pass's first steps, no run
bq.tb_queue_order("tbr", qq, S[4], AGENT, bq.tb_cfg(), time.time()); bq.tb_queue_save("tbr", qq, BROOT); qq = q()
check("6 the accept-newer request is dropped for the newest requested SHA", qq["dropped"].get(S[0], {}).get("for") == S[3])
check("6 the exact older request is kept", [p["sha"] for p in qq["pending"]][:1] == [S[3]] and S[1] in [p["sha"] for p in qq["pending"]])
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=True)
check("6 accept-newer while the newer SHA is pending: pending, naming the newer SHA", code == 3 and f"pending tbr {S[3]}" in line and f"requested {S[0]}" in line)
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=False)
check("6 exact lookup of the dropped SHA is not given the newer SHA", code == 3 and S[3] not in line and f"pending tbr {S[0]}" in line)
reset(); STEPS.clear()
req(S[0], "acc", newer=True); req(S[3], "tipper"); bq.trunk_baseline_pass()
check("6 the dropped SHA never runs; the newer one does", runs() == [S[3]] and not os.path.exists(bq.tb_dir("tbr", S[0], BROOT)))
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=True)
check("6 accept-newer: done with the newer folder, both SHAs named", code == 0 and line.startswith(f"done {bq.tb_dir('tbr', S[3], BROOT)}")
      and f"standing in for the requested {S[0]}" in line and f"compare against {S[3][:12]}" in line)
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=False)
check("6 exact: never the newer folder", code != 0 and bq.tb_dir("tbr", S[3], BROOT) not in line)
req(S[0], "strict2"); bq.trunk_baseline_pass()
check("6 an exact request for a dropped SHA still runs it after all", runs() == [S[3], S[0]] and S[0] not in q()["dropped"]
      and CLI.baseline_lookup("tbr", S[0])[1].startswith(f"done {bq.tb_dir('tbr', S[0], BROOT)}"))
reset()
req(S[0], "acc", newer=True); req(S[0], "strict"); req(S[3], "tipper"); bq.trunk_baseline_pass()
check("6 one exact requester keeps the SHA (mixed requesters)", runs() == [S[3], S[0]])
reset()
bq.tb_publish("tbr", S[4], {"protected.txt": "P\n"}, {"setup": 0}, BROOT)   # a published newer SHA, nobody pending for it
req(S[2], "acc", newer=True); bq.trunk_baseline_pass()
check("6 accept-newer is served by a published newer SHA without any new run", runs() == [] and q()["dropped"][S[2]]["for"] == S[4]
      and CLI.baseline_lookup("tbr", S[2], accept_newer=True)[0] == 0)
req(S[4], "x", newer=True); bq.trunk_baseline_pass()
check("6 a request for a SHA already published is answered without a run", runs() == [] and q()["ended"][S[4]]["outcome"] == "published")
reset()
req(S[4], "x", newer=True); bq.trunk_baseline_pass()
check("6 accept-newer with nothing newer: its own SHA runs", runs() == [S[4]])
# A dropped record whose stand-in can no longer answer must not hold a later accept-newer request forever (review round 1)
reset(); MODE["setup"] = 1
req(S[0], "acc", newer=True); req(S[3], "tipper"); bq.trunk_baseline_pass(); MODE["setup"] = 0
qq = q(); qq["ended"][S[3]]["at"] = int(time.time()) - 3 * 3600; bq.tb_queue_save("tbr", qq, BROOT)
check("6 setup: the stand-in failed and its answer is past the ttl", runs() == [S[3], S[3]] and q()["dropped"][S[0]]["for"] == S[3])
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=True)
check("6 a stale failed stand-in: the lookup reports the requested SHA", code == 3 and f"pending tbr {S[0]}" in line and "standing in" not in line)
req(S[0], "acc2", newer=True); bq.trunk_baseline_pass()
check("6 a stale failed stand-in: the requested SHA runs", runs() == [S[3], S[3], S[0]] and S[0] not in q()["dropped"]
      and CLI.baseline_lookup("tbr", S[0], accept_newer=True)[1].startswith(f"done {bq.tb_dir('tbr', S[0], BROOT)}"))
reset()
req(S[0], "acc", newer=True); req(S[3], "tipper"); bq.trunk_baseline_pass()
shutil.rmtree(bq.tb_dir("tbr", S[3], BROOT))
check("6 setup: the stand-in folder is pruned", runs() == [S[3]] and q()["dropped"][S[0]]["for"] == S[3] and not bq.tb_ready("tbr", S[3], BROOT))
code, line = CLI.baseline_lookup("tbr", S[0], accept_newer=True)
check("6 a pruned stand-in: the lookup reports the requested SHA", code == 3 and f"pending tbr {S[0]}" in line and "standing in" not in line)
req(S[0], "acc3", newer=True); bq.trunk_baseline_pass()
check("6 a pruned stand-in: the requested SHA runs", runs() == [S[3], S[0]] and S[0] not in q()["dropped"]
      and CLI.baseline_lookup("tbr", S[0], accept_newer=True)[0] == 0)
bq.tb_publish("tbr", S[3], {"protected.txt": "P\n"}, {"setup": 0}, BROOT)   # the stand-in published again
req(S[1], "acc4", newer=True); bq.trunk_baseline_pass(); req(S[1], "acc5", newer=True); bq.trunk_baseline_pass()
check("6 a live stand-in still folds a later request", runs() == [S[3], S[0]] and q()["dropped"][S[1]]["for"] == S[3]
      and q()["dropped"][S[1]]["by"] == ["acc4", "acc5"] and not q()["pending"])

# ---- (7) mode switch ----
reset()
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"], mode="every-sha")
check("7 every-sha: the tick starts a pass with no request", bq.trunk_baseline_tick() is True); bq._tb["thread"].join(120)
check("7 every-sha: the trunk tip ran, as queue-10 did", runs() == [S[4]] and bq.tb_ready("tbr", S[4], BROOT)
      and bq.tb_runs_rows(BROOT)[-1]["mode"] == "every-sha" and bq.tb_runs_rows(BROOT)[-1]["requested_by"] == "-")
req(S[1], "ignored"); STEPS.clear(); bq._tb.update(last=0.0); bq.trunk_baseline_tick(); bq._tb["thread"].join(120)
check("7 every-sha leaves the inbox alone and runs no requested SHA", runs() == [] and len(os.listdir(INBOX)) == 1)
check("7 every-sha: the helper writes no request and says none", CLI.baseline_lookup("tbr", S[1])[0] == 1 and "every-sha" in CLI.baseline_lookup("tbr", S[1])[1])
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"]); bq._tb.update(last=0.0)
check("7 back to on-demand: the waiting request starts a pass", bq.trunk_baseline_tick() is True); bq._tb["thread"].join(120)
check("7 on-demand: exactly the requested SHA ran", runs() == [S[1]])
reset(); bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"], enabled=False)
req(S[1], "x"); check("7 enabled false: no pass even with a request", bq.trunk_baseline_tick() is False)
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"])
bq.DRY = True; check("7 dry runs start no pass even with a request", bq.trunk_baseline_tick() is False); bq.DRY = False

# ---- (8) adversarial inbox ----
reset()
VICTIM = os.path.join(T, "victim"); os.makedirs(VICTIM)
open(os.path.join(VICTIM, f"tbr@{S[1]}@evil@exact@11"), "w").write("x")
os.symlink(VICTIM, INBOX)
check("8 a symlinked inbox: nothing is read or deleted through it", bq.tb_inbox_take(bq.tb_cfg()) == {} and len(os.listdir(VICTIM)) == 1)
try: req(S[1], "a"); wrote = True
except OSError: wrote = False
check("8 the helper refuses to write through a symlinked inbox", not wrote and len(os.listdir(VICTIM)) == 1)
os.remove(INBOX); os.makedirs(INBOX)
os.symlink(os.path.join(VICTIM, f"tbr@{S[1]}@evil@exact@11"), os.path.join(INBOX, f"tbr@{S[2]}@lnk@exact@11"))
for junk in ("README", f"tbr@{S[1]}@a@maybe@11", f"nope@{S[1]}@a@exact@11", f"BLOOM@{S[1]}@a@exact@11", ".old.tmp", ".fresh.tmp"):
    open(os.path.join(INBOX, junk), "w").write("x")
os.makedirs(os.path.join(INBOX, "adir"))
os.utime(os.path.join(INBOX, ".old.tmp"), (time.time() - 3600, time.time() - 3600))
FUT = req(S[3], "future"); os.utime(FUT, (time.time() + 10 ** 6, time.time() + 10 ** 6))
LOG.clear(); took = bq.tb_inbox_take(bq.tb_cfg())
check("8 only the well-formed regular request is taken", list(took) == ["tbr"] and [r["sha"] for r in took["tbr"]] == [S[3]])
check("8 a future file time is clamped to now", took["tbr"][0]["at"] <= time.time())
check("8 the symlink entry is removed, its target is intact", not os.path.lexists(os.path.join(INBOX, f"tbr@{S[2]}@lnk@exact@11"))
      and len(os.listdir(VICTIM)) == 1)
check("8 junk and unknown repos removed, a fresh temp file and a folder kept", sorted(os.listdir(INBOX)) == [".fresh.tmp", "adir"])
check("8 each removal is logged", sum("ignored and removed" in m for m in LOG) == 5)
os.makedirs(os.path.join(BROOT, "tbr"), exist_ok=True)
for bad in ("{not json", "[]", json.dumps({"pending": [{"sha": "x"}, 5], "running": "y", "ended": {"z": {}}, "dropped": {S[0]: {"sha": S[0]}}})):
    open(bq.tb_queue_path("tbr", BROOT), "w").write(bad)
    check(f"8 a corrupt queue.json reads as empty ({bad[:12]!r})", q()["pending"] == [] and q()["running"] is None and q()["ended"] == {} and q()["dropped"] == {})

# ---- (9) refusals and failures ----
reset()
g(AGENT, "fetch", "-q", "origin", "side")   # the agent clone knows the side commit, but it is not on the trunk
req(SIDE, "offtrunk"); req("f" * 40, "unknown"); bq.trunk_baseline_pass()
check("9 a SHA that is not on the trunk is refused and never run", runs() == [] and q()["ended"][SIDE]["outcome"] == "refused"
      and q()["ended"]["f" * 40]["outcome"] == "refused")
code, line = CLI.baseline_lookup("tbr", SIDE)
check("9 the helper reports the refusal as none", code == 1 and "ended refused: not a commit on origin/trunk" in line and "run the trunk checks yourself" in line)
reset(); bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"], max_behind=2)
req(S[0], "far"); req(S[2], "near"); bq.trunk_baseline_pass()
check("9 more than max_behind commits behind: refused; within: run", runs() == [S[2]] and q()["ended"][S[0]]["outcome"] == "refused"
      and "4 commits behind" in q()["ended"][S[0]]["why"])
reset(); bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"])
old = req(S[1], "slow"); os.utime(old, (time.time() - 7300, time.time() - 7300)); bq.trunk_baseline_pass()
check("9 a request older than request_ttl_s expires unrun", runs() == [] and q()["ended"][S[1]]["outcome"] == "expired")
req(S[1], "again"); bq.trunk_baseline_pass()
check("9 a new request for an expired SHA runs it", runs() == [S[1]])
reset(); MODE["setup"] = 1
req(S[3], "s"); bq.trunk_baseline_pass()
check("9 a failed setup is tried max_attempts (2) times, then ended", runs() == [S[3], S[3]] and q()["ended"][S[3]]["outcome"] == "setup-failed"
      and not os.path.exists(bq.tb_dir("tbr", S[3], BROOT)))
code, line = CLI.baseline_lookup("tbr", S[3])
check("9 the helper reports the failure as none", code == 1 and "ended setup-failed" in line)
req(S[3], "s2"); bq.trunk_baseline_pass()
check("9 a final failure is not run again within the ttl", len(runs()) == 2 and "s2" in q()["ended"][S[3]]["by"])
reset(); MODE.update(setup=0, secret=True)
req(S[3], "w"); bq.trunk_baseline_pass()
check("9 withheld output: one run, nothing published, ended withheld", runs() == [S[3]] and q()["ended"][S[3]]["outcome"] == "withheld"
      and not os.path.exists(bq.tb_dir("tbr", S[3], BROOT)))
MODE["secret"] = False
reset()
def broken_fetch(repo): raise RuntimeError("git fetch origin trunk failed: offline")
bq.tb_trunk_sha = broken_fetch; req(S[3], "keep"); bq.trunk_baseline_pass(); bq.tb_trunk_sha = count_fetch
check("9 a fetch error keeps the request pending in queue.json", [p["sha"] for p in q()["pending"]] == [S[3]] and os.listdir(INBOX) == []
      and any("requests kept" in m for m in LOG))
check("9 after an error the tick waits poll_seconds, not the shorter request poll", (bq._tb.update(last=time.time() - 60), bq.trunk_baseline_tick())[1] is False)
bq._tb.update(last=0.0); bq.trunk_baseline_tick(); bq._tb["thread"].join(120)
check("9 the kept request runs once the fetch works", runs() == [S[3]] and not bq._tb["err"])
reset()
qq = q(); qq["running"] = {"sha": S[2], "by": ["crash"], "gates": ["11"], "exact": True, "first": int(time.time()), "last": int(time.time()), "tries": 1, "since": 1}
bq.tb_queue_save("tbr", qq, BROOT)
check("9 an interrupted run counts as work", bq.tb_has_work(bq.tb_cfg()))
bq.trunk_baseline_pass()
check("9 an interrupted run is queued again and run", runs() == [S[2]] and bq.tb_ready("tbr", S[2], BROOT))

# ---- (10) the helper ----
reset()
check("10 bad repo, bad SHA, off: none", CLI.baseline_lookup("nope", S[0])[0] == 1 and CLI.baseline_lookup("tbr", "abc")[0] == 1
      and CLI.baseline_lookup("BLOOM", S[0])[0] == 1)
qq = q(); now = time.time()
qq["running"] = {"sha": S[4], "by": ["r"], "gates": ["11"], "exact": True, "first": 0, "last": 0, "tries": 1, "since": int(now) - 600}
qq["pending"] = [{"sha": s, "by": ["p"], "gates": ["11"], "exact": True, "first": 0, "last": int(now), "tries": 0} for s in (S[3], S[2])]
qq["eta_s"] = 1800; bq.tb_queue_save("tbr", qq, BROOT)
code, line = CLI.baseline_lookup("tbr", S[4], now=now)
check("10 running: pending with the remaining time", code == 3 and "running since" in line and "ETA ~20 min" in line)
code, line = CLI.baseline_lookup("tbr", S[2], now=now)
check("10 queued second: position and ETA", code == 3 and "position 2 of 2" in line and "ETA ~80 min" in line)
code, line = CLI.baseline_lookup("tbr", S[1], now=now)
check("10 not read yet: pending with an ETA", code == 3 and "not read by the runner yet" in line and "ETA ~50 min" in line)
class Clock:
    def __init__(self): self.t = time.time(); self.sleeps = []
    def time(self): return self.t
    def sleep(self, s): self.sleeps.append(s); self.t += s
    def __getattr__(self, k): return getattr(time, k)
def run_cli(argv, clock):
    real = CLI.time; CLI.time = clock; out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            try: CLI.main.__globals__["sys"].argv = ["bqueue"] + argv; CLI.main(); code = 0
            except SystemExit as e: code = e.code
    finally: CLI.time = real
    return code, out.getvalue()
ck = Clock(); code, out = run_cli(["baseline-request", "tbr", S[1], "--gate", "gate 11", "--by", "rv-1", "--wait", "100"], ck)
check("10 the wait is bounded: exit 3 after at most --wait seconds of sleep", code == 3 and "pending tbr" in out and sum(ck.sleeps) == 100
      and all(s <= 20 for s in ck.sleeps))
check("10 the request file names the requester and the slugged gate", os.listdir(INBOX) == [f"tbr@{S[1]}@rv-1@exact@gate-11"])
ck = Clock(); code, out = run_cli(["baseline-request", "tbr", S[1], "--gate", "11", "--by", "rv-1", "--wait", "99999"], ck)
check("10 --wait is capped at wait_max_s", code == 3 and sum(ck.sleeps) == 1800)
class Publisher(Clock):
    def sleep(self, s):
        super().sleep(s)
        if len(self.sleeps) == 2: bq.tb_publish("tbr", S[1], {"protected.txt": "P\n"}, {"setup": 0}, BROOT)
ck = Publisher(); code, out = run_cli(["baseline-request", "tbr", S[1], "--gate", "11", "--wait", "300"], ck)
check("10 published while waiting: exit 0 with the folder", code == 0 and out.startswith(f"done {bq.tb_dir('tbr', S[1], BROOT)}") and len(ck.sleeps) == 2)
n = len(os.listdir(INBOX)); ck = Clock(); code, out = run_cli(["baseline-request", "tbr", S[1], "--gate", "11"], ck)
check("10 already done: exit 0, no wait, no new request", code == 0 and ck.sleeps == [] and len(os.listdir(INBOX)) == n)
code, out = run_cli(["baseline-request", "tbr", S[1], "--gate", "!!!"], Clock())
check("10 a gate with no usable name is a usage error", code == 2)
os.environ["BQ_ITEM"] = "item-from-unit"; shutil.rmtree(INBOX)
code, out = run_cli(["baseline-request", "tbr", S[0], "--gate", "11", "--wait", "0"], Clock()); os.environ.pop("BQ_ITEM")
check("10 the requester defaults to the unit's BQ_ITEM; --wait 0 looks once", code == 3 and os.listdir(INBOX) == [f"tbr@{S[0]}@item-from-unit@exact@11"])
rc, out = cli("baseline-request", "tbr", S[0], "--gate", "11", "--by", "sub", "--wait", "0", "--accept-newer")
check("10 the command line itself: exit 3, and it writes a newer-accepting request file", rc == 3 and out.startswith("pending tbr")
      and f"tbr@{S[0]}@sub@newer@11" in os.listdir(INBOX))
rc, out = cli("baseline-request", "tbr", S[1], "--gate", "11", "--wait", "0")
check("10 the command line, done: exit 0 and the folder", rc == 0 and out.startswith(f"done {bq.tb_dir('tbr', S[1], BROOT)}"))

# ---- (11) STATUS.md ----
reset()
bq.tb_runs_append(BROOT, {"at": "2001-01-01T00:00:00+00:00", "repo": "tbr", "sha": S[0], "outcome": "published", "seconds": 999, "mode": "on-demand",
                          "requested_by": "yesterday", "gates": "11"})
req(S[3], "a"); req(S[3], "b"); bq.trunk_baseline_pass(); req(S[2], "c")
line = bq.tb_status_line()
check("11 the daily count counts only today's runs", "mode on-demand; today 1 run(s), 1 published" in line and "2 requester(s)" in line)
bq.tb_inbox_take(bq.tb_cfg())   # what the runner would read: c's request goes pending
qq = q(); qq["pending"] = [{"sha": S[2], "by": ["c"], "gates": ["11"], "exact": True, "first": 0, "last": 0, "tries": 0}]; bq.tb_queue_save("tbr", qq, BROOT)
check("11 pending requests are counted", "now 0 running, 1 request(s) pending" in bq.tb_status_line())
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"], mode="sometimes")
check("11 an unknown mode is named", "unknown mode 'sometimes' read as on-demand" in bq.tb_status_line())
bq.SETTINGS["trunk_baseline"] = dict(SAVED, repos=["tbr"], enabled=False)
check("11 off says off", bq.tb_status_line() == "- Trunk baseline: off (trunk_baseline.enabled)")
src = open(os.path.join(ROOT, "bqlib", "status.py"), encoding="utf-8").read()
check("11 render_status writes the baseline line", "L.append(tb_status_line())" in src.split("def render_status", 1)[1].split("\ndef ", 1)[0])

for k, v in REAL.items(): setattr(bq, k, v)
shutil.rmtree(T, ignore_errors=True); shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
