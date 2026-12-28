"""queue-51-verified-tree-cache (T3 t321): one runner-owned full check per (repo, commit, tree, base, node, command, version).
Run: python3 -I tests/test_verified_cache.py

A scratch BQ_HOME, a local origin and clone, and a fake sandbox step (vc_run_step) stand in for BLOOM and the bqv unit. Probes:
 (1) the key changes with repo, commit, tree, base, node, command and version, and refuses malformed inputs;
 (2) inputs: a clean tree gives origin/<trunk>'s tip as base; a dirty or untracked file gives no inputs (no reuse);
 (3) end to end: one run per key, steps pinned to that tip, files then `done`, modes 0755/0644, status published;
 (4) no reuse across tree, node, command or version; the same key is never run twice;
 (5) publish guard: tracked or untracked change, HEAD moved, secret output, node mismatch, failed setup, timeout, no summary;
 (6) trust: a group-writable file, a symlink, a foreign owner or a missing `done` is never a result;
 (7) a newer head of the item cancels the older run; the review note waits for a running check and names the folder;
 (8) the watch starts the check once a commit settles during an agent run; `bqueue verified` reports done/running/none;
 (9) disabled: no note, no thread, no prompt line (the old flow); prune keeps the newest 200; vc_run_step's unit, cancel, timeout;
 (10) review fix round 1: same tree with other commits (amended subject, add-then-revert, the push re-commit) are new keys
      with no reuse; a stale running status is none; the runner-start sweep; the watch checks a resumed agent's own head;
 (11) review fix round 2: one check per head across origin/<trunk> moves: a moved tip neither cancels, repeats nor discards the
      head's check; the helper, the review note and a later reviewer read it, naming its base; a base older than the fork point,
      off origin/<trunk>, or for another node is never reused;
 (12) PR-BQ-B: vc_history_key: the same tree and the same commits (messages, trailers, identities, paths, blobs) under new ids read the
      green result; a changed subject or trailer, an add-then-revert of a secret blob, a red or untrusted result do not."""
import os, sys, tempfile, importlib.util, json, shutil, stat, subprocess, threading, time, io, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqverified-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("# vc-a\ndo the thing\n")
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
VROOT = os.path.join(home, "verified")
json.dump({"claude_slots": 5, "verified_cache": {"root": VROOT, "settle_s": 1, "poll_s": 1,
                                                 "repos": {"vr": {"install": "npm ci", "build": "npm run build", "check": "npm run check",
                                                                  "summary": "dist/gate-summary.json"}}}},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"vr": {"path": "/nonexistent", "slug": "o/vr", "trunk": "main", "check": "npm run check"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
AG = sys.modules["bqlib.agents"]; CLI = sys.modules["bqlib.cli"]
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []
bq.log = lambda m: LOG.append(m)
bq.DRY = False; bq._IS_RUNNER[0] = True
AG.in_agent_root = lambda p: True   # only the cache's own test (vc_applies); git and sh keep the real rule

# ---- a local origin, the agent clone (the item worktree) and a private verify worktree path ----
T = tempfile.mkdtemp(prefix="bqvc-git-")
ORG, WT, VWT = os.path.join(T, "origin"), os.path.join(T, "agent"), os.path.join(T, "vwt", "wt")
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
os.makedirs(ORG); g(ORG, "init", "-q", "-b", "main"); g(ORG, "config", "user.email", "q@x"); g(ORG, "config", "user.name", "q")
open(os.path.join(ORG, ".gitignore"), "w").write("dist/\nnode_modules/\n"); open(os.path.join(ORG, "f"), "w").write("one\n")
g(ORG, "add", "."); g(ORG, "commit", "-q", "-m", "one")
subprocess.run(["git", "clone", "-q", ORG, WT], check=True, capture_output=True)
g(WT, "config", "user.email", "q@x"); g(WT, "config", "user.name", "q"); g(WT, "checkout", "-q", "-b", "queue/vc-a")
FORK = g(WT, "rev-parse", "HEAD")
open(os.path.join(ORG, "f"), "w").write("main moved\n"); g(ORG, "commit", "-q", "-am", "main two"); g(WT, "fetch", "-q", "origin")
def commit(text, msg="c"):
    open(os.path.join(WT, "g"), "w").write(text); g(WT, "add", "g"); g(WT, "commit", "-q", "-m", msg); return g(WT, "rev-parse", "HEAD")
H1 = commit("a\n")
bq.agent_repo_path = lambda repo: WT
AG.vc_worktree = lambda id: VWT
NODE = [22]
AG.vc_node_major = lambda cfg=None: NODE[0]
it = {"id": "vc-a", "repo": "vr", "base": "@trunk", "areas": "x/", "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-",
      "commit_subject": "queue(vc-a): <summary>", "title": "t", "adopt": "-"}

# ---- the fake sandbox step: records what ran where, with which base ----
STEPS = []; MODE = {"check_rc": 0, "secret": False, "node": "v22.4.1", "setup": 0, "summary": True, "hold": None, "tamper": None, "timeout": None}
ENVQ = {k: v for k, v in os.environ.items() if k not in ("BARK_BASE_REF", "BARK_COMMIT_SCOPE_BASE")}
def fake_step(id, wt, cmd, timeout, cancel=None):
    pre, raw = cmd.split("; ", 1)
    bases = subprocess.run(["bash", "-c", pre + '; printf "%s %s" "$BARK_BASE_REF" "$BARK_COMMIT_SCOPE_BASE"'], env=ENVQ, capture_output=True, text=True).stdout.split()
    STEPS.append((id, raw, g(wt, "rev-parse", "HEAD"), tuple(bases)))
    hold = MODE["hold"]
    if hold and raw == "npm run check":
        while not hold.is_set() and not (cancel and cancel.is_set()): time.sleep(0.02)
        if cancel and cancel.is_set(): return 143, "", "stopped\n"
    if MODE["timeout"] == raw: return 124, "", "(timed out)\n"
    if raw == "node --version": return 0, MODE["node"] + "\n", ""
    if raw in ("npm ci", "npm run build"): return MODE["setup"], "fine\n", ""
    if raw == "npm run check":
        if MODE["tamper"] == "tracked": open(os.path.join(wt, "f"), "w").write("edited\n")
        if MODE["tamper"] == "untracked": open(os.path.join(wt, "planted.txt"), "w").write("x\n")
        if MODE["tamper"] == "moved": g(wt, "-c", "user.email=q@x", "-c", "user.name=q", "commit", "-q", "--allow-empty", "-m", "moved")
        out = "ok   lockfile integrity (5ms)\n" + ("API_KEY=" + "Zq9" * 8 + "x!\n" if MODE["secret"] else "")
        return MODE["check_rc"], out, ("failed: commit scope\n" if MODE["check_rc"] else "")
    if raw.startswith("cat -- "): return (0, '{"schemaVersion": 1, "status": "passed"}\n', "") if MODE["summary"] else (1, "", "no such file\n")
    return 99, "", "unexpected step " + raw
REAL_STEP = AG.vc_run_step
AG.vc_run_step = fake_step
def run_once(inp, id="vc-a"):
    r = bq.vc_start(id, inp)
    th = AG._vc["threads"].get(inp["key"])
    if th: th.join(30)
    return r
def inputs(wt=WT): return bq.vc_inputs("vr", wt, "main")[0]

# (1) the key
C = bq.vc_command(bq.vc_cfg()["repos"]["vr"]); A, B, M = "a" * 40, "b" * 40, "d" * 40
k0 = bq.vc_key("vr", M, A, B, 22, C, "1")
check("key is a sha256 and stable", bq.VC_KEY_RE.fullmatch(k0) and k0 == bq.vc_key("vr", M, A, B, 22, C, "1"))
for what, k in (("repo", bq.vc_key("vs", M, A, B, 22, C, "1")), ("commit", bq.vc_key("vr", "e" * 40, A, B, 22, C, "1")),
                ("tree", bq.vc_key("vr", M, "c" * 40, B, 22, C, "1")),
                ("base", bq.vc_key("vr", M, A, "c" * 40, 22, C, "1")), ("node", bq.vc_key("vr", M, A, B, 24, C, "1")),
                ("command", bq.vc_key("vr", M, A, B, 22, C + " --x", "1")), ("version", bq.vc_key("vr", M, A, B, 22, C, "2"))):
    check(f"key changes with the {what}", k != k0)
for bad in (("v r", M, A, B, 22, C, "1"), ("vr", "HEAD", A, B, 22, C, "1"), ("vr", M, "abc", B, 22, C, "1"), ("vr", M, A, "origin/main", 22, C, "1"),
            ("vr", M, A, B, "x", C, "1"), ("vr", M, A, B, 22, " ", "1")):
    try: bq.vc_key(*bad); ok = False
    except ValueError: ok = True
    check(f"key refuses malformed inputs {bad[:5]}", ok)
check("command is install && build && check", C == "npm ci && npm run build && npm run check")

# (2) inputs
i1 = inputs(); TIP = g(WT, "rev-parse", "origin/main")
check("inputs: HEAD, tree and origin/main's tip (what an unpinned run resolves; not the fork point)", i1 and i1["head"] == H1
      and i1["tree"] == g(WT, "rev-parse", "HEAD^{tree}") and i1["base"] == TIP and TIP != FORK)
check("inputs: the key is vc_key of those inputs", i1["key"] == bq.vc_key("vr", H1, i1["tree"], TIP, 22, C, "1"))
os.makedirs(os.path.join(WT, "dist"), exist_ok=True); open(os.path.join(WT, "dist", "x.js"), "w").write("built\n")
check("inputs: ignored build output does not make the tree dirty", inputs() and inputs()["key"] == i1["key"])
open(os.path.join(WT, "g"), "w").write("edited\n")
r = bq.vc_inputs("vr", WT, "main")
check("inputs: a tracked edit gives no inputs (no reuse)", r[0] is None and "uncommitted" in r[1])
g(WT, "checkout", "-q", "--", "g"); open(os.path.join(WT, "new.txt"), "w").write("u\n")
check("inputs: an untracked file gives no inputs (no reuse)", bq.vc_inputs("vr", WT, "main")[0] is None)
os.remove(os.path.join(WT, "new.txt"))
check("inputs: an unknown repo or bad trunk gives none", bq.vc_inputs("zz", WT, "main")[0] is None and bq.vc_inputs("vr", WT, "../x")[0] is None)

# (3) end to end
order = []; _w = AG._tb_write
def rec_write(d, name, text):
    if os.path.basename(os.path.dirname(d)) != "status" and os.path.basename(d) != "status":
        order.append((name, os.path.exists(os.path.join(d, "done"))))
    _w(d, name, text)
AG._tb_write = rec_write
r = run_once(i1); AG._tb_write = _w
D1 = bq.vc_dir("vr", i1["key"])
check("first start runs the check", r == "started" and bq.vc_ready("vr", i1["key"]))
check("steps: node, install, build, check, summary", [s[1] for s in STEPS] == ["node --version", "npm ci", "npm run build", "npm run check", "cat -- dist/gate-summary.json"])
check("every step ran at the key's commit", all(s[2] == H1 for s in STEPS))
check("every step pinned both bases to origin/main's tip", all(s[3] == (TIP, TIP) for s in STEPS))
check("unit id is verify-<id>", all(s[0] == "vc-a" for s in STEPS))
check("files are written first and done last", [n for n, _ in order][-1] == "done" and not any(had for n, had in order)
      and sorted(n for n, _ in order[:-1]) == ["check.txt", "exit-code", "gate-summary.json", "inputs.json"])
check("published folder is 0755 and its files 0644", stat.S_IMODE(os.stat(D1).st_mode) == 0o755
      and all(stat.S_IMODE(os.stat(os.path.join(D1, f)).st_mode) == 0o644 for f in os.listdir(D1))
      and stat.S_IMODE(os.stat(VROOT).st_mode) == 0o755 and stat.S_IMODE(os.stat(os.path.join(VROOT, "vr")).st_mode) == 0o755)
meta = json.load(open(os.path.join(D1, "inputs.json")))
check("inputs.json records commit, tree, base, node, command, key", meta["head"] == H1 and meta["tree"] == i1["tree"] and meta["base"] == TIP
      and meta["node"] == 22 and meta["command"] == C and meta["key"] == i1["key"] and meta["env"] == {"BARK_BASE_REF": TIP, "BARK_COMMIT_SCOPE_BASE": TIP})
check("check.txt keeps the output and exit code", "ok   lockfile integrity" in open(os.path.join(D1, "check.txt")).read()
      and open(os.path.join(D1, "exit-code")).read() == "0\n" and json.load(open(os.path.join(D1, "gate-summary.json")))["status"] == "passed")
check("status file says published", (bq.vc_status("vr", i1["key"]) or {}).get("state") == "published")
check("the verify worktree is removed afterwards", not os.path.exists(VWT))

# (4) no reuse across inputs; never twice for one key
STEPS.clear()
check("same key again: done, nothing runs", bq.vc_start("vc-a", i1) == "done" and STEPS == [])
H2 = commit("b\n"); i2 = inputs()
check("a new tree is a new key with no result", i2["key"] != i1["key"] and not bq.vc_ready("vr", i2["key"]))
NODE[0] = 24; i3 = inputs(); NODE[0] = 22
check("another node major is a new key with no result", i3["key"] not in (i1["key"], i2["key"]) and not bq.vc_ready("vr", i3["key"]))
bq.SETTINGS["verified_cache"]["repos"]["vr"]["check"] = "npm run check -- --x"; i4 = inputs()
bq.SETTINGS["verified_cache"]["repos"]["vr"]["check"] = "npm run check"
check("another command is a new key with no result", i4["key"] != i2["key"] and not bq.vc_ready("vr", i4["key"]))
bq.SETTINGS["verified_cache"]["version"] = 2; i5 = inputs(); del bq.SETTINGS["verified_cache"]["version"]
check("a version bump is a new key with no result", i5["key"] != i2["key"] and not bq.vc_ready("vr", i5["key"]))
check("the old tree's result stays only under its own key", bq.vc_ready("vr", i1["key"]))
MODE["check_rc"] = 1; STEPS.clear(); run_once(i2); MODE["check_rc"] = 0
D2 = bq.vc_dir("vr", i2["key"])
check("a red check is published as red (same verdict)", bq.vc_ready("vr", i2["key"]) and open(os.path.join(D2, "exit-code")).read() == "1\n"
      and "failed: commit scope" in open(os.path.join(D2, "check.txt")).read())

# (5) publish guard
def guard(name, why, **mode):
    MODE.update(mode); txt = commit(f"{name}\n", name); inp = inputs(); STEPS.clear(); LOG.clear()
    run_once(inp)
    for k in mode: MODE[k] = {"check_rc": 0, "secret": False, "node": "v22.4.1", "setup": 0, "summary": True, "tamper": None, "timeout": None}[k]
    st = bq.vc_status("vr", inp["key"]) or {}
    check(f"guard {name}: nothing published", not os.path.exists(bq.vc_dir("vr", inp["key"])) and not bq.vc_ready("vr", inp["key"]))
    check(f"guard {name}: status not-published ({why})", st.get("state") == "not-published" and st.get("why") == why)
    return inp
guard("tracked", "changed", tamper="tracked")
guard("untracked", "changed", tamper="untracked")
guard("moved", "moved", tamper="moved")
iw = guard("secret", "withheld", secret=True)
STEPS.clear()
check("guard secret: a withheld key is not run again", bq.vc_start("vc-a", iw) == "gave-up" and STEPS == [])
guard("node", "node-mismatch", node="v20.1.0")
guard("setup", "setup-failed", setup=1)
guard("timeout", "timeout", timeout="npm run check")
guard("summary", "no-summary", summary=False)
ia = inputs(); STEPS.clear(); MODE["summary"] = False
check("a failed key is retried once, then given up", run_once(ia) == "started" and bq.vc_start("vc-a", ia) == "gave-up" and not bq.vc_ready("vr", ia["key"]))
MODE["summary"] = True

# (6) trust
os.chmod(os.path.join(D1, "check.txt"), 0o664)
check("trust: a group-writable file is not a result", not bq.vc_ready("vr", i1["key"]))
os.chmod(os.path.join(D1, "check.txt"), 0o644); check("trust: restored file is a result again", bq.vc_ready("vr", i1["key"]))
os.chmod(D1, 0o775); check("trust: a group-writable folder is not a result", not bq.vc_ready("vr", i1["key"])); os.chmod(D1, 0o755)
os.chmod(os.path.join(VROOT, "vr"), 0o777); check("trust: a writable repo folder is not a result", not bq.vc_ready("vr", i1["key"]))
os.chmod(os.path.join(VROOT, "vr"), 0o755)
os.symlink("/etc/hostname", os.path.join(D1, "extra"))
check("trust: a symlink inside is not a result", not bq.vc_ready("vr", i1["key"])); os.remove(os.path.join(D1, "extra"))
FAKEK = "e" * 64; os.symlink(D1, os.path.join(VROOT, "vr", FAKEK))
check("trust: a symlinked key folder is not a result", not bq.vc_ready("vr", FAKEK)); os.remove(os.path.join(VROOT, "vr", FAKEK))
_own = AG.vc_owner_uid; AG.vc_owner_uid = lambda: os.getuid() + 1
check("trust: files of another owner are not a result", not bq.vc_ready("vr", i1["key"]) and bq.vc_status("vr", i1["key"]) is None)
AG.vc_owner_uid = _own
os.rename(os.path.join(D1, "done"), os.path.join(D1, "done.x"))
check("trust: no done, no result", not bq.vc_ready("vr", i1["key"])); os.rename(os.path.join(D1, "done.x"), os.path.join(D1, "done"))
for bad in (("vr", "../" + "a" * 61), ("v/r", "a" * 64), ("vr", "A" * 64)):
    try: bq.vc_dir(*bad); ok = False
    except ValueError: ok = True
    check(f"vc_dir refuses {bad!r}", ok)

# (7) a newer head cancels the older run; the review note waits and names the folder
MODE["hold"] = threading.Event(); HA = commit("slow\n"); ia = inputs(); STEPS.clear()
check("slow run starts", bq.vc_start("vc-a", ia) == "started")
for _ in range(500):
    if any(s[1] == "npm run check" for s in STEPS): break
    time.sleep(0.01)
tha = AG._vc["threads"][ia["key"]]
HB = commit("newer\n"); ib = inputs(); MODE["hold"] = None
check("newer head starts its own run", bq.vc_start("vc-a", ib) == "started")
tha.join(30); AG._vc["threads"][ib["key"]].join(30)
check("the older run is cancelled, nothing published", (bq.vc_status("vr", ia["key"]) or {}).get("state") == "superseded" and not bq.vc_ready("vr", ia["key"]))
check("the newer run is published", bq.vc_ready("vr", ib["key"]))
MODE["hold"] = threading.Event(); HC = commit("review\n"); ic = inputs()
threading.Timer(0.5, MODE["hold"].set).start()
note = bq.vc_review_note(it, WT, "main", HC); MODE["hold"] = None
DC = bq.vc_dir("vr", ic["key"])
check("review note waits for the running check and names its folder", bq.vc_ready("vr", ic["key"]) and f"`{DC}`" in note
      and ic["tree"] in note and HC in note and TIP in note and "Runner note (queue-51)" in note
      and f"`git rev-parse HEAD` prints `{HC}`" in note and "git rev-parse origin/main" not in note
      and f"BARK_BASE_REF={TIP} BARK_COMMIT_SCOPE_BASE={TIP}" in note and f"/{TIP}/done" in note)
check("review note keeps targeted tests and the fail-closed rule", "Targeted tests are still yours" in note and "run the full check yourself" in note)
check("review note: no phase file left behind", bq.sget("vc-a", "phase") is None)
MODE["hold"] = threading.Event(); commit("ended\n"); ie = inputs(); STEPS.clear(); bq.vc_start("vc-a", ie)
for _ in range(500):
    if any(s[1] == "npm run check" for s in STEPS): break
    time.sleep(0.01)
check("an item that ends cancels its running check", bq.vc_cancel("vc-a"))
AG._vc["threads"][ie["key"]].join(30); MODE["hold"] = None
check("the cancelled check publishes nothing", not bq.vc_ready("vr", ie["key"]) and (bq.vc_status("vr", ie["key"]) or {}).get("state") == "superseded"
      and bq.vc_cancel("vc-a") is False)
g(WT, "reset", "-q", "--hard", HC)
check("review note for another head is empty", bq.vc_review_note(it, WT, "main", "f" * 40) == "")
open(os.path.join(WT, "g"), "w").write("dirty\n")
check("review note for a dirty tree is empty", bq.vc_review_note(it, WT, "main", HC) == "")
g(WT, "checkout", "-q", "--", "g")

# (8) the watch during an agent run, and `bqueue verified`
STEPS.clear()
with bq.vc_watch(it, WT, "main") as w:
    check("watch thread runs during the agent run", w.th is not None and w.th.is_alive())
    open(os.path.join(WT, "g"), "w").write("watch\n"); time.sleep(2.5)
    check("watch: a dirty tree starts nothing", STEPS == [])
    g(WT, "add", "g"); g(WT, "commit", "-q", "-m", "watch"); HW = g(WT, "rev-parse", "HEAD")
    for _ in range(100):
        iw2 = inputs()
        if bq.vc_ready("vr", iw2["key"]): break
        time.sleep(0.1)
check("watch: the settled commit got its check", bq.vc_ready("vr", inputs()["key"]) and STEPS and all(s[2] == HW for s in STEPS))
check("watch: the thread stops with the agent run", not w.th.is_alive())
open(os.path.join(home, "queue.tsv"), "w").write("\t".join(bq.COLS) + "\n" + "\t".join(it.get(c, "-") for c in bq.COLS) + "\n")
code, line = CLI.verified_lookup("vc-a", WT)
check("verified: done with the folder", code == 0 and line.startswith(f"done {bq.vc_dir('vr', inputs()['key'])} check exit code 0"))
commit("unchecked\n"); code, line = CLI.verified_lookup("vc-a", WT)
check("verified: a new head without a check is none", code == 1 and "has no check for this commit yet" in line)
check("verified: names the full commit and the origin/main base", g(WT, "rev-parse", "HEAD") in line and f"BARK_COMMIT_SCOPE_BASE={TIP} = origin/main when the check started" in line)
iu = inputs(); bq.vc_set_status("vr", iu["key"], "running", item="vc-a", head=iu["head"])
code, line = CLI.verified_lookup("vc-a", WT)
check("verified: a running check is code 3", code == 3 and line.startswith("running "))
bq.vc_set_status("vr", iu["key"], "not-published", why="changed")
code, line = CLI.verified_lookup("vc-a", WT)
check("verified: not published is none with the reason", code == 1 and "(changed)" in line)
open(os.path.join(WT, "g"), "w").write("dirty\n"); code, line = CLI.verified_lookup("vc-a", WT)
check("verified: a dirty tree is none", code == 1 and "uncommitted" in line); g(WT, "checkout", "-q", "--", "g")
check("verified: an unknown item is none", CLI.verified_lookup("nope", WT)[0] == 1)
# PR #97 follow-up: none results keep their status and reason but no longer tell the implementer to run the full check
open(os.path.join(WT, "g"), "w").write("dirty\n"); _dirty = CLI.verified_lookup("vc-a", WT)[1]; g(WT, "checkout", "-q", "--", "g")
for _name, _line in (("dirty", _dirty), ("unknown", CLI.verified_lookup("nope", WT)[1])):
    check(f"verified: {_name} none never says run the full check yourself", _line.startswith("none: ") and "run the full check yourself" not in _line)
open(os.path.join(WT, "g"), "w").write("dirty\n"); _c, _l = CLI.verified_lookup("vc-a", WT)
check("verified: a dirty tree names its reason and leaves the full check to the runner", _c == 1 and _l.startswith("none: ") and "uncommitted" in _l and "leave the full check to the runner" in _l)
g(WT, "checkout", "-q", "--", "g")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    try: CLI.cmd_verified(type("A", (), {"id": "vc-a", "wt": WT, "wait": 0})()); rc = None
    except SystemExit as e: rc = e.code
check("cmd_verified prints one line and exits with the code", rc == 1 and buf.getvalue().startswith("none: "))

# (9) disabled = the old flow
pr = bq.build_prompts(it, "main", WT, "queue/vc-a", {"key": "opus"})
check("prompts: implement and fix carry the runner line", all("Runner note (queue-51)" in pr[i] and "bqueue.py verified vc-a" in pr[i] for i in (1, 3)))
check("prompts: the review template itself is unchanged", "Runner note (queue-51)" not in pr[2])
bq.SETTINGS["verified_cache"]["enabled"] = False
pr = bq.build_prompts(it, "main", WT, "queue/vc-a", {"key": "opus"}); STEPS.clear()
check("disabled: no prompt line", not any("queue-51" in x for x in pr))
check("disabled: no review note, no kick, no start", bq.vc_review_note(it, WT, "main", g(WT, "rev-parse", "HEAD")) == ""
      and bq.vc_kick(it, WT, "main", "implement") is None and bq.vc_start("vc-a", i2) == "off" and STEPS == [])
with bq.vc_watch(it, WT, "main") as w: check("disabled: no watch thread", w.th is None)
check("disabled: verified says none", CLI.verified_lookup("vc-a", WT)[0] == 1 and "enabled is false" in CLI.verified_lookup("vc-a", WT)[1])
bq.SETTINGS["verified_cache"]["enabled"] = True
AG.in_agent_root = lambda p: False
check("a worktree outside the agent root keeps the old flow", not bq.vc_applies(it, WT) and bq.vc_review_note(it, WT, "main", g(WT, "rev-parse", "HEAD")) == "")
AG.in_agent_root = lambda p: True
bq.DRY = True; check("dry runs keep the old flow", not bq.vc_applies(it, WT) and bq.vc_start("vc-a", i2) == "off"); bq.DRY = False

# prune: the newest 200 key folders stay
PR = os.path.join(home, "prune-root"); os.makedirs(os.path.join(PR, "vr", "status"))
keys = [f"{i:064x}" for i in range(203)]
for i, k in enumerate(keys):
    os.makedirs(os.path.join(PR, "vr", k)); open(os.path.join(PR, "vr", k, "done"), "w").write(k)
    os.utime(os.path.join(PR, "vr", k, "done"), (1_000_000 + i, 1_000_000 + i))
os.makedirs(os.path.join(PR, "vr", "not-a-key"))
for k in (keys[0], keys[-1]):
    open(os.path.join(PR, "vr", "status", k + ".json"), "w").write("{}"); os.utime(os.path.join(PR, "vr", "status", k + ".json"), (1, 1))
gone = bq.vc_prune("vr", PR)
left = sorted(k for k in os.listdir(os.path.join(PR, "vr")) if bq.VC_KEY_RE.fullmatch(k))
check("prune keeps the newest 200 keys", left == sorted(keys[3:]) and sorted(gone) == sorted(keys[:3]))
check("prune leaves other names alone", os.path.isdir(os.path.join(PR, "vr", "not-a-key")))
check("prune drops old status files of removed keys only", sorted(os.listdir(os.path.join(PR, "vr", "status"))) == [keys[-1] + ".json"])
check("keep defaults to 200", bq.vc_cfg()["keep"] == 200 and bq.vc_cfg()["enabled"] is True)

# vc_run_step: unit bqv-verify-<id>, /tmp/wt inside the sandbox, affinity, cancel and timeout stop the unit
seen = {}; stopped = []; rel = threading.Event()
def fake_sandbox(id, wt, cmd, prefix="bqa", etherscan=False): seen.update(id=id, wt=wt, prefix=prefix); return ["systemd-run", "--", *cmd]
class FakePopen:
    def __init__(self, cmd, **kw): seen["cmd"] = cmd; self.returncode = None
    def communicate(self, timeout=None):
        if seen.get("block"): rel.wait(20)
        self.returncode = 0 if not seen.get("block") else -15; return "out\n", ""
saved = (AG.sandbox_cmd, AG.agent_cpus, AG.subprocess.Popen, AG.stop_unit, AG.vc_run_step)
AG.sandbox_cmd, AG.agent_cpus, AG.subprocess.Popen = fake_sandbox, (lambda id: "3,4"), FakePopen
AG.stop_unit = lambda u: (stopped.append(u), rel.set())
try:
    tdir = bq.agent_tmpdir("verify-vc-a"); step = REAL_STEP
    r = step("vc-a", tdir + "/wt", "true", 10)
    check("run step: unit bqv-verify-<id>, /tmp/wt, affinity before --", r == (0, "out\n", "") and seen["id"] == "verify-vc-a" and seen["prefix"] == "bqv"
          and seen["wt"] == "/tmp/wt" and seen["cmd"][:4] == ["systemd-run", "-p", "CPUAffinity=3 4", "--"])
    seen["block"] = True; ev = threading.Event(); threading.Timer(0.3, ev.set).start(); t0 = time.time()
    r = step("vc-a", tdir + "/wt", "true", 30, ev)
    check("run step: cancel stops the unit within seconds", stopped == ["bqv-verify-vc-a"] and time.time() - t0 < 10 and r[0] != 0)
    stopped.clear(); rel.clear(); t0 = time.time()
    r = step("vc-a", tdir + "/wt", "true", 1)
    check("run step: a timeout stops the unit and returns 124", r[0] == 124 and stopped == ["bqv-verify-vc-a"] and time.time() - t0 < 10)
finally:
    AG.sandbox_cmd, AG.agent_cpus, AG.subprocess.Popen, AG.stop_unit, AG.vc_run_step = saved

# _run_item wiring (source): the watch around implement and fix, a kick after each, the review note once per round
src = open(os.path.join(ROOT, "bqlib", "agents.py"), encoding="utf-8").read()
body = src.split("def _run_item(it):", 1)[1].split("\ndef ", 1)[0]
check("run_item: implement runs inside vc_watch", 'with vc_watch(it, wt, base):   # queue-51: the runner\'s check starts once the agent\'s commit settles\n            ok, text = run_agent(id, "implement"' in body)
check("run_item: fix runs inside vc_watch", 'with vc_watch(it, wt, base):\n            ok, ftext = run_agent(id, "fix"' in body)
check("run_item: a kick after implement and after each fix", 'vc_kick(it, wt, base, "implement")' in body and 'vc_kick(it, wt, base, f"fix round {rnd+1}")' in body)
check("run_item: a kick again after each push (a re-committed tree is a new commit)",
      'or "push failed"); return\n    vc_kick(it, wt, base, "push")' in body
      and 'or "push failed after fix"); return\n        vc_kick(it, wt, base, f"push after fix round {rnd+1}")' in body)
check("runner start sweeps stale status", "vc_sweep_stale()" in src.split("def kill_leftover_agents():", 1)[1].split("\ndef ", 1)[0])
check("run_item: an ended item cancels its check", "vc_cancel(id)" in src.split("def run_item(it):", 1)[1].split("\ndef ", 1)[0])
check("run_item: reviewers get the note of their round", "vnote = vc_review_note(it, wt, base, rsha)" in body and 'rev_t + ("\\n\\n" + vnote if vnote else "")' in body)
check("the review and implement templates are not edited", "queue-51" not in open(os.path.join(ROOT, "templates", "review.md")).read()
      and "queue-51" not in open(os.path.join(ROOT, "templates", "implement.md")).read())
check("settings.json turns the cache on with version 1", json.load(open(os.path.join(ROOT, "settings.json")))["verified_cache"]["enabled"] is True)

# (10) review fix round 1: commits, not only trees; origin/<trunk>'s tip; stale status; the resumed agent's own head
def wait_ready(key, n=200):
    for _ in range(n):
        if bq.vc_ready("vr", key): return True
        time.sleep(0.05)
    return bq.vc_ready("vr", key)
H10 = commit("ten\n", "subject one"); i10 = inputs(); run_once(i10)
check("amend: the original commit is published", bq.vc_ready("vr", i10["key"]))
g(WT, "commit", "-q", "--amend", "-m", "subject two"); ia10 = inputs()
check("amend: a subject-only amend keeps the tree but is a new key with no result (gate 11 reads subjects)",
      ia10["tree"] == i10["tree"] and ia10["head"] != H10 and ia10["key"] != i10["key"] and not bq.vc_ready("vr", ia10["key"]))
code, line = CLI.verified_lookup("vc-a", WT)
check("amend: verified says none for the amended commit", code == 1 and "no check for this commit yet" in line)
check("amend: the review note for the amended head is not the old folder", bq.vc_dir("vr", i10["key"]) not in bq.vc_review_note(it, WT, "main", ia10["head"]))
i0 = inputs(); run_once(i0)
open(os.path.join(WT, "s"), "w").write("added outside the areas\n"); g(WT, "add", "s"); g(WT, "commit", "-q", "-m", "add s")
g(WT, "rm", "-q", "s"); g(WT, "commit", "-q", "-m", "revert s"); ir = inputs()
check("add then revert: the same tree again is a new key with no result (history scans read both commits)",
      ir["tree"] == i0["tree"] and ir["key"] != i0["key"] and not bq.vc_ready("vr", ir["key"]))
run_once(ir); rem = g(WT, "rev-parse", "HEAD")
new = subprocess.run(["git", "-C", WT, "commit-tree", ir["tree"], "-p", rem, "-m", "re-committed"], capture_output=True, text=True, check=True).stdout.strip()
g(WT, "reset", "-q", "--soft", new); ip = inputs(); STEPS.clear()
check("push re-commit: the runner's new commit of the same tree is a new key with no result",
      ip["tree"] == ir["tree"] and ip["head"] == new and ip["key"] != ir["key"] and not bq.vc_ready("vr", ip["key"]))
kp = bq.vc_kick(it, WT, "main", "push")
check("push re-commit: the kick after the push checks the new commit", kp and kp["key"] == ip["key"] and wait_ready(ip["key"])
      and STEPS and all(s[2] == new for s in STEPS))
open(os.path.join(ORG, "f"), "w").write("main three\n"); g(ORG, "commit", "-q", "-am", "main three"); g(WT, "fetch", "-q", "origin")
TIP2 = g(WT, "rev-parse", "origin/main"); im = inputs()
check("origin/main moved: same commit, new base, new key with no result", TIP2 != TIP and im["head"] == new and im["base"] == TIP2
      and im["key"] != ip["key"] and not bq.vc_ready("vr", im["key"]))
code, line = CLI.verified_lookup("vc-a", WT)
check("origin/main moved (review fix round 2): verified still hands out the head's result, pinned to the old tip, and names both tips",
      code == 0 and line.startswith(f"done {bq.vc_dir('vr', ip['key'])} ") and f"BARK_COMMIT_SCOPE_BASE={TIP} " in line and f"now {TIP2[:12]}" in line)
STEPS.clear()
check("origin/main moved: the kick does not check this head a second time", bq.vc_kick(it, WT, "main", "push") and STEPS == [] and not bq.vc_ready("vr", im["key"]))
STEPS.clear(); run_once(im)
check("origin/main moved: the new run is pinned to the new tip", STEPS and all(s[3] == (TIP2, TIP2) for s in STEPS) and bq.vc_ready("vr", im["key"]))
# a status from a runner that died
H11 = commit("stale\n"); i11 = inputs()
def put_status(key, state, age_s):
    at = (AG.datetime.datetime.now().astimezone() - AG.datetime.timedelta(seconds=age_s)).isoformat(timespec="seconds")
    bq.vc_set_status("vr", key, state, item="vc-a", head=H11)
    sp = bq.vc_status_path("vr", key); d = json.load(open(sp)); d["at"] = at; AG._tb_write(os.path.dirname(sp), key + ".json", json.dumps(d))
TO = bq.vc_cfg()["timeout_s"]
put_status(i11["key"], "running", TO + 1000); code, line = CLI.verified_lookup("vc-a", WT)
check("stale: a running status older than the time-out is none, not running", code == 1 and "stale" in line)
put_status(i11["key"], "running", 60); code, line = CLI.verified_lookup("vc-a", WT)
check("stale: a fresh running status is still running", code == 3)
put_status(i11["key"], "queued", TO + 1000)
check("stale: a queued status counts as pending until the runner-start sweep", CLI.verified_lookup("vc-a", WT)[0] == 3)
kq, kr = "1" * 64, "2" * 64
bq.vc_set_status("vr", kq, "queued"); bq.vc_set_status("vr", kr, "running")
gone = bq.vc_sweep_stale(VROOT)
check("sweep: queued and running status files of the previous runner are removed", sorted(gone) == sorted([i11["key"], kq, kr])
      and bq.vc_status("vr", kq) is None and bq.vc_status("vr", i11["key"]) is None)
check("sweep: published and not-published status files stay", (bq.vc_status("vr", im["key"]) or {}).get("state") == "published"
      and (bq.vc_status("vr", iw["key"]) or {}).get("state") == "not-published")
code, line = CLI.verified_lookup("vc-a", WT)
check("sweep: verified then waits for the watch (no check yet), not for a dead run", code == 1 and "no check for this commit yet" in line)
# the resumed agent's watch checks the head it starts on; a fresh fix round does not re-check the head the reviewers read
STEPS.clear(); bq.sset("vc-a", "reviewed-sha", "0" * 40)
with bq.vc_watch(it, WT, "main"):
    ok = wait_ready(i11["key"], 100)
check("watch: a resumed agent's own unchecked head gets its check without a new commit", ok and STEPS and all(s[2] == H11 for s in STEPS))
H12 = commit("reviewed\n"); i12 = inputs(); bq.sset("vc-a", "reviewed-sha", H12); STEPS.clear()
with bq.vc_watch(it, WT, "main"): time.sleep(3)
check("watch: the head the reviewers read is not checked again at the start of a fix round", STEPS == [] and not bq.vc_ready("vr", i12["key"]))
g(WT, "reset", "-q", "--hard", "origin/main")
with bq.vc_watch(it, WT, "main"): time.sleep(3)
check("watch: a fresh implement on the trunk tip starts nothing", STEPS == [])
# the same head while origin/main moves: the running check finishes, and is the head's check (review fix round 2)
def wait_check(n0=0, k=200):
    for _ in range(k):
        if sum(1 for s in STEPS if s[1] == "npm run check") > n0: return True
        time.sleep(0.05)
    return False
def move_main(text):
    open(os.path.join(ORG, "f"), "w").write(text + "\n"); g(ORG, "commit", "-q", "-am", text); g(WT, "fetch", "-q", "origin")
    return g(WT, "rev-parse", "origin/main")
g(WT, "checkout", "-q", "-B", "queue/vc-a", H12); MODE["hold"] = threading.Event(); STEPS.clear(); bq.sset("vc-a", "reviewed-sha", "0" * 40)
with bq.vc_watch(it, WT, "main"):
    wait_check()
    TIP4 = move_main("main four"); time.sleep(3)
    first_runs = sum(1 for s in STEPS if s[1] == "npm run check")
    code, line = CLI.verified_lookup("vc-a", WT)
    check("helper: origin/main moved during the runner's check: the head's check is still running (not none yet)",
          code == 3 and line.startswith(f"running {bq.vc_dir('vr', i12['key'])} ") and f"now {TIP4[:12]}" in line)
    MODE["hold"].set(); wait_ready(i12["key"], 200); time.sleep(3)
    i13 = inputs()
MODE["hold"] = None
check("watch: a fetch of origin/main does not cancel the running check of the same head",
      first_runs == 1 and (bq.vc_status("vr", i12["key"]) or {}).get("state") == "published")
check("watch: once it finished, the head is not checked again at the new tip (one check per head only)",
      sum(1 for s in STEPS if s[1] == "npm run check") == 1 and i13["base"] == TIP4 and i13["key"] != i12["key"] and not bq.vc_ready("vr", i13["key"]))
code, line = CLI.verified_lookup("vc-a", WT)
check("helper: after the move the head's published check is done", code == 0 and line.startswith(f"done {bq.vc_dir('vr', i12['key'])} "))

# (11) review fix round 2: the review round reads the head's one check across origin/main moves
F = bq.vc_find
# (a) a check started before the review keeps running when the tip moves at review start, and the note reads it
H14 = commit("fourteen\n"); i14 = inputs(); MODE["hold"] = threading.Event(); STEPS.clear()
bq.vc_kick(it, WT, "main", "implement"); wait_check()
TIP5 = move_main("main five"); box = {}
rt = threading.Thread(target=lambda: box.update(note=bq.vc_review_note(it, WT, "main", H14))); rt.start(); time.sleep(1)
check("review start after a move: the running check of this head is not superseded", AG._vc["threads"][i14["key"]].is_alive()
      and (bq.vc_status("vr", i14["key"]) or {}).get("state") == "running" and sum(1 for s in STEPS if s[1] == "npm run check") == 1)
MODE["hold"].set(); rt.join(30); MODE["hold"] = None
D14 = bq.vc_dir("vr", i14["key"])
check("review start after a move: the note names the head's own check and its base", f"`{D14}`" in box.get("note", "") and f"`{i14['base']}`" in box["note"]
      and i14["base"] != TIP5 and sum(1 for s in STEPS if s[1] == "npm run check") == 1)
# (b) reviewer 2 after another move: the same folder, no new check
TIP6 = move_main("main six"); STEPS.clear()
check("a later reviewer after another move gets the same note and nothing new runs", bq.vc_review_note(it, WT, "main", H14) == box["note"] and STEPS == [])
check("vc_start with the worktree: the head's published check at an older tip is done", bq.vc_start("vc-a", inputs(), WT) == "done" and STEPS == [])
# (c) the tip moves during the review wait: the note is still given
H15 = commit("fifteen\n"); i15 = inputs(); MODE["hold"] = threading.Event(); STEPS.clear(); box = {}
rt = threading.Thread(target=lambda: box.update(note=bq.vc_review_note(it, WT, "main", H15))); rt.start(); wait_check()
move_main("main seven"); MODE["hold"].set(); rt.join(30); MODE["hold"] = None
check("a move during the review wait: the note is still given for the check that ran", f"`{bq.vc_dir('vr', i15['key'])}`" in box.get("note", "")
      and sum(1 for s in STEPS if s[1] == "npm run check") == 1)
code, line = CLI.verified_lookup("vc-a", WT)
check("the implementer's helper after the move: done with that check", code == 0 and line.startswith(f"done {bq.vc_dir('vr', i15['key'])} "))
# (d) a base older than the head's fork point, or not on origin/main, is never the head's result
g(WT, "checkout", "-q", "-B", "queue/vc-b", "origin/main"); H16 = commit("on the new tip\n"); i16 = inputs()
for name, b in (("older than the fork point", TIP5), ("not on origin/main", H15)):
    k = bq.vc_key("vr", H16, i16["tree"], b, 22, i16["command"], i16["version"])
    bq.vc_publish("vr", k, {"check.txt": "x\n", "exit-code": "0\n"}, {"key": k})
    bq.vc_set_status("vr", k, "published", item="vc-a", head=H16, tree=i16["tree"], base=b, node=22)
    check(f"fork point: a published check pinned to a base {name} is not reused", bq.vc_ready("vr", k) and F(i16, WT) is None
          and CLI.verified_lookup("vc-a", WT)[0] == 1)
    shutil.rmtree(bq.vc_dir("vr", k)); os.remove(bq.vc_status_path("vr", k))
k = bq.vc_key("vr", H16, i16["tree"], i16["base"], 23, i16["command"], i16["version"])
bq.vc_publish("vr", k, {"check.txt": "x\n", "exit-code": "0\n"}, {"key": k})
bq.vc_set_status("vr", k, "published", item="vc-a", head=H16, tree=i16["tree"], base=i16["base"], node=23)
check("another node's published check of the head is not reused", F(i16, WT) is None)
bq.vc_set_status("vr", "3" * 64, "published", item="vc-a", head=H16, tree=i16["tree"], base=i16["base"], node=22)
check("a status file whose name is not the key of its fields is ignored", F(i16, WT) is None)
os.remove(bq.vc_status_path("vr", "3" * 64))
FORK16 = i16["base"]; move_main("main eight"); i16b = inputs(); k = bq.vc_key("vr", H16, i16["tree"], FORK16, 22, i16["command"], i16["version"])
bq.vc_publish("vr", k, {"check.txt": "x\n", "exit-code": "0\n"}, {"key": k})
bq.vc_set_status("vr", k, "published", item="vc-a", head=H16, tree=i16["tree"], base=FORK16, node=22)
f16 = F(i16b, WT)
check("fork point: a check pinned exactly to the fork point, behind the moved tip, is reused (control)",
      i16b["base"] != FORK16 and f16 and f16["state"] == "done" and f16["key"] == k and f16["base"] == FORK16)
g(WT, "checkout", "-q", "queue/vc-a")

# (12) PR-BQ-B: vc_history_key: another commit id with the same tree and the same base..HEAD history reads the green result; nothing else
DATE = [1700000000]
def hist(name, *commits, who="q"):
    """A branch on origin/main with these (message, {file: text or None}) commits, each made at a new time. The inputs of its head."""
    g(WT, "checkout", "-q", "-B", name, "origin/main")
    for msg, files in commits:
        for f, v in files.items():
            if v is None: g(WT, "rm", "-q", f)
            else: open(os.path.join(WT, f), "w").write(v); g(WT, "add", f)
        DATE[0] += 60
        # GIT_AUTHOR_NAME wins over user.name; CI sets it, so the identity has to go in the environment.
        env = dict(os.environ, GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL=f"{who}@x", GIT_COMMITTER_NAME=who, GIT_COMMITTER_EMAIL=f"{who}@x",
                   GIT_AUTHOR_DATE=f"{DATE[0]} +0000", GIT_COMMITTER_DATE=f"{DATE[0]} +0000")
        subprocess.run(["git", "-C", WT, "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", msg], check=True, capture_output=True, env=env)
    return inputs()
MSG = "queue(vc-a): add h\n\nPrompt: p.md\nResult: done"; ONE = (MSG, {"h": "h1\n"}); TWO = ("queue(vc-a): more", {"h2": "x\n"})
SECRET = "KEY=" + "Zq9" * 8
for bc_, hr, want in ((None, None, False), ({"enabled": False}, None, False), ({"enabled": True}, None, True), ({"enabled": True}, False, False), (None, True, True), (None, "yes", False)):
    if bc_ is None: bq.SETTINGS.pop("build_cache", None)
    else: bq.SETTINGS["build_cache"] = bc_
    if hr is None: bq.SETTINGS["verified_cache"].pop("history_reuse", None)
    else: bq.SETTINGS["verified_cache"]["history_reuse"] = hr
    check(f"history: build_cache {bc_} and history_reuse {hr} give {want}", bq.vc_cfg()["history_reuse"] is want)
bq.SETTINGS.pop("build_cache", None); del bq.SETTINGS["verified_cache"]["history_reuse"]
o = hist("h-0", ("queue(vc-a): off", {"h0": "0\n"})); run_once(o)
check("history: off by default, nothing is stored and nothing is reused", "history_key" not in bq.vc_status("vr", o["key"]) and F(hist("h-1", ("queue(vc-a): off", {"h0": "0\n"})), WT) is None)
bq.SETTINGS["verified_cache"]["history_reuse"] = True
o = hist("h-a", ONE, TWO); STEPS.clear(); run_once(o); DO = bq.vc_dir("vr", o["key"]); stO = bq.vc_status("vr", o["key"])
check("history: the key is stored with the result and in its status", bq.VC_KEY_RE.fullmatch(stO.get("history_key", "")) and json.load(open(os.path.join(DO, "inputs.json")))["history_key"] == stO["history_key"])
h = hist("h-b", ONE, TWO); f = F(h, WT); STEPS.clear()
check("history HIT: identical tree, subjects, trailers and blobs under a new commit id", h["head"] != o["head"] and h["tree"] == o["tree"] and h["key"] != o["key"]
      and bq.vc_own_history_key(h, WT) == stO["history_key"] and f and f["state"] == "done" and f["key"] == o["key"] and f["ran"] == o["head"])
note = bq.vc_review_note(it, WT, "main", h["head"]); code, line = CLI.verified_lookup("vc-a", WT)
check("history HIT: nothing runs again, for the runner, the reviewers and `bqueue verified`", bq.vc_start("vc-a", h, WT) == "done" and STEPS == [] and f"`{DO}`" in note and code == 0 and line.startswith(f"done {DO} "))
check("history HIT: both say which commit the check ran on", f"commit `{o['head']}`, which this commit repeats" in note and "exactly this commit" not in note.split("Inputs:")[0] and f"checked as commit {o['head']}" in line and f"commit {h['head']}," in line)
subprocess.run(["git", "-C", WT, "commit", "-q", "--amend", "--no-edit", "--date=now"], check=True, capture_output=True,
               env=dict(os.environ, GIT_AUTHOR_NAME="q", GIT_AUTHOR_EMAIL="q@x", GIT_COMMITTER_NAME="q", GIT_COMMITTER_EMAIL="q@x"))
am = inputs()
check("history HIT: an amend that changes nothing but the id", am["head"] != h["head"] and (F(am, WT) or {}).get("key") == o["key"])
def miss(name, inp, same_tree=True):
    STEPS.clear()
    check(f"history MISS: {name}", (inp["tree"] == o["tree"]) == same_tree and inp["head"] != o["head"] and F(inp, WT) is None and CLI.verified_lookup("vc-a", WT)[0] == 1 and STEPS == [])
miss("a changed subject", hist("h-c", (MSG.replace("add h", "add  h"), ONE[1]), TWO))
miss("a changed trailer", hist("h-d", (MSG.replace("Result: done", "Result: partial"), ONE[1]), TWO))
miss("a removed trailer", hist("h-e", (MSG.split("\n\n")[0], ONE[1]), TWO))
miss("a trailer that differs only by a carriage return", hist("h-f", (MSG.replace("p.md", "p.md\r"), ONE[1]), TWO))
miss("another author", hist("h-g", ONE, TWO, who="r"))
miss("the commits in another order", hist("h-h", TWO, ONE))
miss("the same change as one commit", hist("h-i", (MSG, {"h": "h1\n", "h2": "x\n"})))
sec = hist("h-j", ONE, ("queue(vc-a): more", {"h2": "x\n", "leak": SECRET + "\n"}), ("queue(vc-a): drop", {"leak": None}))
check("history: the secret blob is in the range, not in the tree", SECRET in g(WT, "log", "-p", "origin/main..HEAD") and not os.path.exists(os.path.join(WT, "leak")))
miss("add-then-revert of a secret blob, identical tree", sec)
two = hist("h-k", ONE, TWO, ("queue(vc-a): try", {"leak": SECRET + "\n"}), ("queue(vc-a): drop", {"leak": None})); STEPS.clear(); run_once(two)
miss("add-then-revert where only the reverted blob differs", hist("h-l", ONE, TWO, ("queue(vc-a): try", {"leak": SECRET + "2\n"}), ("queue(vc-a): drop", {"leak": None})))
miss("another tree", hist("h-m", ONE, ("queue(vc-a): more", {"h2": "y\n"})), same_tree=False)
hist("h-b", ONE, TWO); h = inputs()
bq.SETTINGS["verified_cache"]["history_reuse"] = False; check("history: off switch", F(h, WT) is None); bq.SETTINGS["verified_cache"]["history_reuse"] = True
NODE[0] = 24; check("history MISS: another node major", F(inputs(), WT) is None); NODE[0] = 22
bq.SETTINGS["verified_cache"]["version"] = 2; check("history MISS: another version", F(inputs(), WT) is None); del bq.SETTINGS["verified_cache"]["version"]
bq.vc_set_status("vr", h["key"], "not-published", why="withheld", item="vc-a", head=h["head"], tree=h["tree"], base=h["base"], node=22)
check("history: a head whose own check ended without a result keeps that answer", F(h, WT)["state"] == "ended"); os.remove(bq.vc_status_path("vr", h["key"]))
bq.vc_set_status("vr", o["key"], "published", **{k: v for k, v in stO.items() if k in ("item", "head", "tree", "base", "node")})
check("history: a result stored without a history key is not reused", F(h, WT) is None)
bq.vc_set_status("vr", o["key"], "published", **{k: v for k, v in stO.items() if k not in ("state", "key", "at")}); check("history: control, the restored record is", F(h, WT) is not None)
os.chmod(os.path.join(DO, "check.txt"), 0o664); check("history: an untrusted folder is not reused", F(h, WT) is None); os.chmod(os.path.join(DO, "check.txt"), 0o644)
RED = ("queue(vc-a): red", {"red": "r\n"}); r1 = hist("h-n", RED); MODE["check_rc"] = 1; run_once(r1); MODE["check_rc"] = 0
check("history: a red result is never reused", bq.vc_ready("vr", r1["key"]) and F(hist("h-o", RED), WT) is None)
c1 = hist("h-p", ONE); cite = c1["head"][:9]; hist("h-p", ONE)   # the same commit again (new date), then a commit that names one of its own range
g(WT, "reset", "-q", "--hard", c1["head"]); open(os.path.join(WT, "log"), "w").write(f"reviewed at {cite}\n"); g(WT, "add", "log"); g(WT, "commit", "-q", "-m", "log")
check("history: no key when a changed line names a commit of the range", bq.vc_history_digest(WT, c1["base"], g(WT, "rev-parse", "HEAD")) == "")
g(WT, "reset", "-q", "--hard", c1["head"]); g(WT, "commit", "-q", "--allow-empty", "-m", f"see {cite.upper()}")
check("history: no key when a message names a commit of the range", bq.vc_history_digest(WT, c1["base"], g(WT, "rev-parse", "HEAD")) == "")
check("history: no key for an empty range or a bad id", bq.vc_history_digest(WT, c1["base"], c1["base"]) == "" and bq.vc_history_digest(WT, "main", c1["head"]) == "" and bq.vc_history_digest(WT, c1["base"], "0" * 40) == "")
g(WT, "checkout", "-q", "-B", "h-q", "origin/main"); g(WT, "commit", "-q", "--allow-empty", "-m", "side"); g(WT, "checkout", "-q", "-B", "h-r", c1["head"]); g(WT, "merge", "-q", "--no-ff", "-m", "merge side", "h-q")
check("history: a merge has a digest, and its parents count", bq.VC_KEY_RE.fullmatch(bq.vc_history_digest(WT, c1["base"], g(WT, "rev-parse", "HEAD"))))
D0 = "f" * 64; hk = bq.vc_history_key("vr", A, B, 22, C, "1", D0)
check("history key changes with every input and is never a vc_key", len({hk, k0, bq.vc_history_key("vs", A, B, 22, C, "1", D0), bq.vc_history_key("vr", B, B, 22, C, "1", D0), bq.vc_history_key("vr", A, A, 22, C, "1", D0),
      bq.vc_history_key("vr", A, B, 24, C, "1", D0), bq.vc_history_key("vr", A, B, 22, C + " x", "1", D0), bq.vc_history_key("vr", A, B, 22, C, "2", D0), bq.vc_history_key("vr", A, B, 22, C, "1", "e" * 64)}) == 9)
g(WT, "checkout", "-q", "queue/vc-a")

shutil.rmtree(T, ignore_errors=True); shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
