"""queue-17-later-gates-clean-checkout: the later gates run in a fresh detached checkout of the PR head.
Run: python3 -I tests/test_later_gates.py   (prints "all probes pass")

A scratch BQ_HOME and scratch git repos. gh, node, npm, sudo and systemd-run are fakes. Nothing here uses the network.

 A  later_gates_cmd: both Node legs, their node checks, the PR base, shell quoting (bq6-007)
 B  stray_files and is_dirty: untracked files count (bq5-003), Python caches do not, a git error fails closed
 C  owner_ok: a real calendar date, no later than tomorrow (bq5-004)
 D  STATUS.md keeps a PR on Charlie's list when owner_ok rejects its file (bq5-010)
 E  a cached CI answer is read again after the known-red lists change (bq5-012)
 F  red-line parsers: past a blank line (bq5-008), and for any known gate (bq5-009)
 G  verify_later_gates in a fresh detached checkout (bq4-003 (d), bq5-006)
 H  the review-binding note names the file the check read (bq5-005)

Against origin/main 8bf69e2 every group has failing probes."""
import os, re, json, shlex, signal, shutil, tempfile, datetime, subprocess, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqlater-")
for d in ("state", "prompts", "logs", "atmp", "agent-tmp"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS", "FAKE_FAIL", "FAKE_FAIL_ON", "FAKE_V22", "FAKE_V24"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
bq.DRY = False
fails, GROUP = [], ""
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")
def new_name(name):
    """A name queue-17 adds. On origin/main it is missing: that is a failed probe, not a crash."""
    f = getattr(bq, name, None)
    check(f"{name} exists", f is not None)
    return f if f is not None else (lambda *a, **k: None)
LOG = []
bq.log = lambda msg: LOG.append(str(msg))
def logged(text): return sum(text in l for l in LOG)

# ---- fakes: gh, node and npm (on PATH) ----
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
_real_sh = bq.sh
PR_BASE, GH, PRS = [""], [], {}
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
    if cmd and cmd[0] == "gh":
        GH.append(list(cmd))
        if cmd[:3] == ["gh", "pr", "view"]: return RR(0, PR_BASE[0] + "\n") if PR_BASE[0] else RR(1, "", "no such PR")
        if cmd[:3] == ["gh", "pr", "edit"]:
            p = PRS[cmd[3]]
            for a, b in zip(cmd, cmd[1:]):
                if a == "--add-label" and b not in p["labels"]: p["labels"].append(b)
                if a == "--remove-label" and b in p["labels"]: p["labels"].remove(b)
            return RR(0)
        if cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd; return RR(0)
        return RR(1, "", "offline test: no gh")
    return _real_sh(cmd, cwd, env, timeout, input)
bq.sh = fake_sh
ITEMS = []
def row(id, repo="r"): return {"id": id, "repo": repo, "areas": "docs/x/", "kind": "code", "prompt_file": "p.md", "model": "opus",
                               "depends": "-", "base": "@trunk", "title": id, "adopt": "-"}
bq.parse_tsv = lambda f: list(ITEMS) if os.path.basename(str(f)) == "queue.tsv" else []

BIN22, BIN24, NO24 = (os.path.join(home, n) for n in ("bin22", "bin24", "no-node24"))
FAKE_LOG, PATH0 = os.path.join(home, "fake.log"), os.environ.get("PATH", "/usr/bin:/bin")
NODE_SH = r'''#!/bin/sh
# fake node: prints a version, logs its arguments and the CI setup to $FAKE_LOG, never writes in its working folder
leg=$(basename "$(dirname "$0")")
if [ "$1" = "--version" ]; then
  if [ "$leg" = bin22 ]; then echo "${FAKE_V22:-v22.23.5}"; else echo "${FAKE_V24:-v24.23.0}"; fi
  exit 0
fi
{ printf '%s' "$leg"; for a in "$@"; do printf ' [%s]' "$a"; done; echo; } >> "$FAKE_LOG"
if [ "$1" = scripts/check-all.mjs ]; then
  { echo "cwd $(pwd -P)"; echo "event $(cat "$GITHUB_EVENT_PATH")"; echo "scope $BARK_COMMIT_SCOPE_BASE"; echo "ci $CI"; } >> "$FAKE_LOG"
  if [ -n "$FAKE_FAIL_ON" ] && [ "$leg" = "$FAKE_FAIL_ON" ]; then echo "failed: $FAKE_FAIL" >&2; exit 1; fi
fi
exit 0
'''
NPM_SH = "#!/bin/sh\necho \"npm $*\" >> \"$FAKE_LOG\"\n"
for d, files in ((BIN22, {"node": NODE_SH, "npm": NPM_SH}), (BIN24, {"node": NODE_SH}), (NO24, {})):
    os.makedirs(d)
    for n, body in files.items():
        open(os.path.join(d, n), "w").write(body); os.chmod(os.path.join(d, n), 0o755)
os.environ["FAKE_LOG"] = FAKE_LOG
bq.NODE24 = os.path.join(BIN24, "node")

# ---- scratch repos: the agent clone, the item worktree made from it ----
def run(*a, cwd=None): return subprocess.run(list(a), cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
def g(repo, *a): return run("git", "-C", repo, *a)
def write(repo, path, text):
    p = os.path.join(repo, path); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(text)
def new_repo(name):
    r = os.path.join(home, name); os.makedirs(r)
    g(r, "init", "-q", "-b", "main"); g(r, "config", "user.email", "q@x"); g(r, "config", "user.name", "q"); g(r, "config", "commit.gpgsign", "false")
    return r
CHECKALL = 'const GATES = [\n  ["protected-regions", ["node", "p.mjs"]],\n  ["urls", ["node", "u.mjs"]],\n  ["openapi", ["node", "o.mjs"]],\n];\n'
CLONE = new_repo("clone")
write(CLONE, "a", "a\n"); g(CLONE, "add", "a"); g(CLONE, "commit", "-q", "-m", "base"); BASE = g(CLONE, "rev-parse", "HEAD")
g(CLONE, "checkout", "-q", "-b", "side"); write(CLONE, "s", "s\n"); g(CLONE, "add", "s"); g(CLONE, "commit", "-q", "-m", "side"); SIDE = g(CLONE, "rev-parse", "HEAD")
g(CLONE, "checkout", "-q", "main")
write(CLONE, "scripts/check-all.mjs", CHECKALL); write(CLONE, ".gitignore", "node_modules/\n")
g(CLONE, "add", "."); g(CLONE, "commit", "-q", "-m", "head"); HEAD = g(CLONE, "rev-parse", "HEAD")
WT = os.path.join(home, "wt-item"); g(CLONE, "worktree", "add", "-q", "-b", "item", WT, HEAD)
CLONE_GIT = os.path.realpath(os.path.join(CLONE, ".git"))

# ---- A: later_gates_cmd, run by bash with the fake node and npm ----
GROUP = "A"
def run_cmd(nxt, n24dir, extra=None):
    open(FAKE_LOG, "w").close()
    env = dict(os.environ, PATH=BIN22 + ":" + PATH0, TMPDIR=os.path.join(home, "atmp"), **(extra or {}))
    p = subprocess.run(["bash", "-c", bq.later_gates_cmd(nxt, BASE, n24dir)], cwd=CLONE, env=env, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr, open(FAKE_LOG).read().splitlines()
def gate_runs(lines): return [l for l in lines if "[scripts/check-all.mjs]" in l]
rc, out, fl = run_cmd("urls", BIN24)
check("both legs pass: exit 0", rc == 0)
check("the Node 22 leg runs before the Node 24 leg", 0 <= out.find("=== later gates on node 22 ===") < out.find("=== later gates on node 24 ==="))
check("lockfile check, install and build run once, first", fl[:3] == ["bin22 [scripts/lockfile-check.mjs]", "npm ci --no-audit --no-fund", "npm run build"])
check("check-all runs from urls on each node", gate_runs(fl) == ["bin22 [scripts/check-all.mjs] [--from] [urls]", "bin24 [scripts/check-all.mjs] [--from] [urls]"])
_event = 'event {"pull_request":{"base":{"sha":"%s"}}}' % BASE
check("each leg gets the PR base as event and scope", fl.count(_event) == 2 and fl.count("scope " + BASE) == 2 and fl.count("ci true") == 2)
rc, out, fl = run_cmd("urls", BIN24, {"FAKE_V22": "v20.11.1"})
check("a wrong Node 22 stops before the install", rc == 97 and "=== later gates: node v20.11.1 is not 22 ===" in out and not any(l.startswith("npm") for l in fl))
rc, out, fl = run_cmd("urls", BIN24, {"FAKE_V24": "v22.23.5"})
check("a Node 24 that is really 22 stops its leg", rc == 97 and "=== later gates: node v22.23.5 is not 24 ===" in out and len(gate_runs(fl)) == 1)
rc, out, fl = run_cmd("urls", NO24)
check("no node in the Node 24 folder: never run on 22", rc == 97 and "is not 24 ===" in out and gate_runs(fl) == ["bin22 [scripts/check-all.mjs] [--from] [urls]"])
check("the exit code is the module's constant", new_name("LATER_NODE_MISMATCH") == 97)
_evil = [f"x$(touch {home}/pwned1)", f"x`touch {home}/pwned2`", f"x;touch {home}/pwned3;#", "x' \"y"]
for _n, _e in enumerate(_evil):
    rc, out, fl = run_cmd(_e, BIN24)
    check(f"odd gate name {_n} reaches check-all unchanged", rc == 0 and gate_runs(fl) == [f"{leg} [scripts/check-all.mjs] [--from] [{_e}]" for leg in ("bin22", "bin24")])
check("no odd gate name ran a command (bq6-007)", not any(os.path.exists(os.path.join(home, f"pwned{i}")) for i in (1, 2, 3)))
rc, out, fl = run_cmd("urls", BIN24, {"FAKE_FAIL_ON": "bin22", "FAKE_FAIL": "urls"})
check("a Node 22 failure skips the Node 24 leg", rc == 1 and len(gate_runs(fl)) == 1 and bq.later_gates_failures(out, rc, "urls") == "local check-all --from urls (node 22): urls")
rc, out, fl = run_cmd("urls", BIN24, {"FAKE_FAIL_ON": "bin24", "FAKE_FAIL": "urls"})
check("a Node 24 failure is named by its leg", rc == 1 and bq.later_gates_failures(out, rc, "urls") == "local check-all --from urls (node 24): urls")

# ---- B: stray_files and is_dirty (bq5-003) ----
GROUP = "B"
stray = new_name("stray_files")
RB = new_repo("rb")
write(RB, "alpha.txt", "a\n"); write(RB, ".gitignore", "node_modules/\n"); write(RB, "lib/__pycache__/keep.txt", "k\n")
g(RB, "add", "-f", "."); g(RB, "commit", "-q", "-m", "one")
check("a clean tree has no stray files", stray(RB) == [] and not bq.is_dirty(RB))
write(RB, "new.test.ts", "x")
check("an untracked file marks the tree dirty", stray(RB) == ["new.test.ts"] and bq.is_dirty(RB))
os.remove(os.path.join(RB, "new.test.ts"))
write(RB, "pkg/__pycache__/m.cpython-313.pyc", "x"); write(RB, "__pycache__/x.pyc", "x"); write(RB, "node_modules/x/i.js", "x")
check("untracked Python caches and ignored files do not count", stray(RB) == [] and not bq.is_dirty(RB))
write(RB, "pkg/__pycache__.py", "x")
check("a file named like the cache folder still counts", stray(RB) == ["pkg/__pycache__.py"])
os.remove(os.path.join(RB, "pkg/__pycache__.py"))
write(RB, "lib/__pycache__/keep.txt", "changed\n")
check("a tracked change inside a cache folder counts", stray(RB) == ["lib/__pycache__/keep.txt"] and bq.is_dirty(RB))
g(RB, "checkout", "--", "lib/__pycache__/keep.txt")
g(RB, "mv", "alpha.txt", "beta gamma.txt")
check("a staged rename is listed once, by its new name", stray(RB) == ["beta gamma.txt"])
g(RB, "mv", "beta gamma.txt", "alpha.txt")
write(RB, "odd\nname.txt", "x")
check("a file name with a newline is read whole", stray(RB) == ["odd\nname.txt"])
os.remove(os.path.join(RB, "odd\nname.txt"))
NOT_REPO = os.path.join(home, "not-a-repo"); os.makedirs(NOT_REPO)
check("git status fails: no list, and the tree counts as dirty", stray(NOT_REPO) is None and bq.is_dirty(NOT_REPO))
bq.DRY = True; _dry = bq.is_dirty(NOT_REPO); bq.DRY = False
check("a dry run is never dirty, as before", _dry is False)

# ---- C: owner_ok dates (bq5-004 hardening) ----
GROUP = "C"
def approved(text): bq.sset("c1", "owner-approved", text); return bq.owner_ok("c1")
def day(n): return (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
check("a past dated decision counts", approved("owner 2026-12-10 t183u: approved"))
check("today and tomorrow count", approved(f"owner {day(0)} t1") and approved(f"owner {day(1)} t1"))
check("two days ahead does not count", not approved(f"owner {day(2)} t1"))
check("an impossible date does not count", not any(approved(f"owner {d} t1") for d in ("2026-02-30", "2099-99-99", "2026-13-01")))
check("an undated approval does not count", not approved("approved by Charlie") and not approved("owner ok 2026-12-10"))

# ---- D: STATUS.md and owner_ok (bq5-010) ----
GROUP = "D"
OWNER_NOTE = "round 1: needs Charlie's decision on the scope"
_dsaved = {k: getattr(bq, k) for k in ("main_red_status_line", "registers_stale_status_line", "supply_low_line", "pace_status_note", "host_line",
                                         "last_start_ts", "blocker_summary", "fable_warning_line", "ready_items", "status_note", "model_label")}
bq.main_red_status_line = bq.registers_stale_status_line = bq.supply_low_line = bq.fable_warning_line = lambda *a: None
bq.pace_status_note = lambda *a: ""; bq.host_line = lambda *a: "ok"; bq.last_start_ts = lambda *a: 0; bq.blocker_summary = lambda *a: {}
bq.ready_items = lambda *a: []; bq.status_note = lambda id, st: bq.sget(id, "note") or ""; bq.model_label = lambda it: "opus"
for _id, _oa in (("d-undated", "approved by Charlie in chat"), ("d-dated", "owner 2026-12-10 t183u: merge as is")):
    bq.sset(_id, "pr", f"https://github.com/o/r/pull/{len(_id)}"); bq.sset(_id, "status", "done-blocked"); bq.sset(_id, "note", OWNER_NOTE)
    bq.sset(_id, "owner-approved", _oa)
check("the owner note asks for a decision", bq.merge_signal_for("done-blocked", OWNER_NOTE) == "needs-owner-decision")
try:
    bq.render_status([row("d-undated"), row("d-dated")], None, {}, (0, 0, 0, 0)); _st = open(bq.P("STATUS.md")).read()
except Exception as e: _st = ""; check(f"render_status runs ({type(e).__name__}: {str(e)[:80]})", False)
_ask = _st.split("## Waiting for Charlie's decision", 1)[1].split("\n|", 1)[0] if "## Waiting for Charlie's decision" in _st else ""
_rows = {l.split("|")[1].strip(): l for l in _st.splitlines() if l.startswith("| d-")}
check("an undated approval leaves the PR on Charlie's list", "- d-undated: " in _ask)
check("a dated approval takes the PR off the list", "- d-dated: " not in _ask)
check("the row says the undated file is ignored", "owner-approved file ignored" in _rows.get("d-undated", ""))
check("the dated row shows the approval", "owner-approved: owner 2026-12-10 t183u" in _rows.get("d-dated", ""))
for k, v in _dsaved.items(): setattr(bq, k, v)

# ---- E: the CI answer and the known-red lists (bq5-012) ----
GROUP = "E"
known_tag = new_name("known_red_tag")
_E, _H12 = "e1", HEAD[:12]
bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]; bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/"]}
_t1 = known_tag()
bq.sset(_E, "ci-" + _H12, ""); bq.sset(_E, f"ci-{_H12}.known", _t1 or "")
GH.clear()
check("same known lists: the cached answer is used", bq.ci_unexpected_failures(_E, "https://github.com/o/r/pull/9", HEAD) == [] and not GH)
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/", "region:fees"]}
check("the tag follows the known lines", known_tag() not in (None, _t1))
GH.clear()
check("changed known lines: CI is read again", bq.ci_unexpected_failures(_E, "https://github.com/o/r/pull/9", HEAD) is None and any(c[:3] == ["gh", "pr", "checks"] for c in GH))
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/"]}; bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions", "urls"]
check("the tag follows the known gates", known_tag() not in (None, _t1))
bq.sdel(_E, f"ci-{_H12}.known"); bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]; GH.clear()
check("an answer with no tag (before queue-17) is read again", bq.ci_unexpected_failures(_E, "https://github.com/o/r/pull/9", HEAD) is None and GH)

# ---- F: red-line parsers (bq5-008, bq5-009) ----
GROUP = "F"
TS = "2026-12-09T16:44:01.1234567Z "
PROT_LOG = "\n".join(TS + l for l in [
    "ok   lockfile (12ms)", "FAIL protected-regions (812ms)", "last 25 lines of protected-regions:",
    "protected regions check failed: whole:packages/execution/ digest changed", "",
    "region:packages/fees/src/fee.ts#bark-fee digest changed", "ok   urls (40ms)", "failed: protected-regions"])
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/ digest changed"]}
check("a line after a blank line is still read", bq.gate_error_lines(PROT_LOG) == ["region:packages/fees/src/fee.ts#bark-fee digest changed", "whole:packages/execution/ digest changed"])
check("so the new protected line blocks", bq.unknown_red_lines("protected-regions", PROT_LOG) == ["protected-regions: new red line not on the trunk: region:packages/fees/src/fee.ts#bark-fee digest changed"])
URLS_LOG = "\n".join(TS + l for l in [
    "FAIL urls (100ms)", "last 25 lines of urls:", "dead: docs/a.md", "failed: urls",
    "dead: docs/b.md", "##[endgroup]", "dead: docs/c.md",
    "FAIL openapi (9ms)", "route changed: /v1/quote", "ok   lint (5ms)"])
bq.SETTINGS["known_trunk_red_lines"] = {"urls": ["dead: docs/a.md"]}
check("another known gate: a new line blocks", bq.unknown_red_lines("urls", URLS_LOG) == ["urls: new red line not on the trunk: dead: docs/b.md"])
bq.SETTINGS["known_trunk_red_lines"] = {"urls": ["dead: docs/a.md", "dead: docs/b.md"]}
check("another known gate: only known lines pass", bq.unknown_red_lines("urls", URLS_LOG) == [])
check("the section ends at the next gate", bq.unknown_red_lines("openapi", URLS_LOG) == ["openapi: new red line not on the trunk: route changed: /v1/quote"])
check("a gate with no lines fails closed", bq.unknown_red_lines("lint", "FAIL lint (3ms)\nok   x (1ms)") == ["lint: no error lines found in the log to compare with the trunk"])
for _bad in ("dead: docs/a.md", {"dead: docs/a.md": True}):
    bq.SETTINGS["known_trunk_red_lines"] = {"urls": _bad}
    check(f"known lines as a {type(_bad).__name__}, not a list: none match", len(bq.unknown_red_lines("urls", URLS_LOG)) == 2)
bq.SETTINGS.pop("known_trunk_red_lines", None); bq.SETTINGS.pop("known_trunk_red_gates", None)

# ---- G: verify_later_gates, fresh detached checkout (bq4-003 (d), bq5-006) ----
GROUP = "G"
URL = "https://github.com/o/r/pull/7"
bq._IS_RUNNER[0] = True
REAL_CMD, CALLS, PREV = bq.later_gates_cmd, [], {}
FACTS = os.path.join(home, "facts.txt")
def facts(then="true"):
    """A stand-in for the gates: it notes where it ran, then runs `then`. It writes only outside its working folder."""
    steps = ["pwd -P", "git rev-parse HEAD", "git symbolic-ref -q HEAD || echo detached",
             "git rev-parse --path-format=absolute --git-common-dir", 'echo "tmp=$TMPDIR"']
    return "{ " + "; ".join(steps) + "; } > " + shlex.quote(FACTS) + "; " + then
def read_facts():
    try: return open(FACTS).read().splitlines() + [""] * 5
    except FileNotFoundError: return [""] * 5
def vrun(id, script=None, base=None, stopped=("protected-regions",), jobs=None, head=None, wt=None):
    """One verify_later_gates call, then a wait for the run it started.
    Returns (value, recorded result, whether it started a run)."""
    PR_BASE[0] = BASE if base is None else base
    bq.sset(id, "pr", URL)
    if wt is not False: bq.sset(id, "wt-started", wt or WT)
    if script is not None: bq.later_gates_cmd = lambda nxt, b, d: (CALLS.append((id, nxt, b, d)), script)[1]
    if os.path.exists(FACTS): os.remove(FACTS)
    h = head or HEAD
    r = bq.verify_later_gates(id, h, list(stopped), jobs)
    th = bq._verify.get(id); started = th is not None and th is not PREV.get(id)
    if th: th.join(120)
    PREV[id] = th
    return r, bq.sget(id, f"later-gates-{h[:12]}"), started
def snapshot(p): return g(p, "rev-parse", "HEAD"), g(p, "status", "--porcelain", "--untracked-files=all"), open(os.path.join(p, "a")).read()
def run_dirs(id): return [n for n in os.listdir(tempfile.gettempdir()) if n.startswith(f"bq-later-{id}-")]
asked_tag = new_name("later_asked_tag")
TRIES = getattr(bq, "LATER_TRIES", 2)

_before = snapshot(WT)
r, k, s = vrun("g-fresh", facts())
f = read_facts(); co = f[0]
check("a first call starts a run and returns None", r is None and s)
check("the run is not in the item worktree", co != "" and co != os.path.realpath(WT))
check("the run has a fresh folder of its own", os.path.basename(co) == "wt" and os.path.basename(os.path.dirname(co)).startswith("bq-later-g-fresh-"))
check("the checkout is detached at the head", f[1:3] == [HEAD, "detached"])
check("the checkout uses the clone's object store", f[3] == CLONE_GIT)
check("TMPDIR is the run's own folder", f[4] == "tmp=" + os.path.dirname(co))
check("the run's folder is gone afterwards", co != "" and not os.path.exists(os.path.dirname(co)) and not run_dirs("g-fresh"))
check("git no longer lists the checkout", co != "" and co not in g(CLONE, "worktree", "list", "--porcelain"))
check("a pass is recorded for the head", k == "")
check("the stop it answers is recorded", bq.sget("g-fresh", f"later-gates-{HEAD[:12]}.at") == asked_tag(["protected-regions"]))
check("the gate after the stop, the PR base, Node 24's folder", CALLS[-1][1:] == ("urls", BASE, BIN24))
check("the next call reads the recorded pass", bq.verify_later_gates("g-fresh", HEAD, ["protected-regions"]) == [])
check("the item worktree is untouched", snapshot(WT) == _before)

r, k, s = vrun("g-fresh", facts(), stopped=("urls",))
check("another stop is not answered from the record", r is None and s and CALLS[-1][1] == "openapi")
check("the new stop's own answer is recorded", k == "" and bq.sget("g-fresh", f"later-gates-{HEAD[:12]}.at") == asked_tag(["urls"]))

open(os.path.join(WT, "a"), "a").write("hand fix\n"); write(WT, "notes.txt", "n")
_before = snapshot(WT)
r, k, s = vrun("g-wt-dirty", facts())
check("a dirty item worktree does not stop the run", s and read_facts()[1] == HEAD)
check("its untracked file leaves no failure behind (bq5-006)", r is None and k == "")
check("the item worktree keeps its changes", snapshot(WT) == _before)
g(WT, "checkout", "--", "a"); os.remove(os.path.join(WT, "notes.txt"))
g(WT, "checkout", "-q", "--detach", BASE)
r, k, s = vrun("g-wt-moved", facts())
check("the item worktree at another commit: the head is still tested", s and read_facts()[1] == HEAD and k == "")
g(WT, "checkout", "-q", "item")

ITEMS.append(row("g-clone"))
_saved_arp = bq.agent_repo_path
bq.agent_repo_path = lambda repo: CLONE if repo == "r" else "/nonexistent/" + str(repo)
r, k, s = vrun("g-clone", facts(), wt=False)
check("no worktree: the checkout is made from the agent clone", s and read_facts()[3] == CLONE_GIT and k == "")
ITEMS.append(row("g-clone-stale"))
r, k, s = vrun("g-clone-stale", facts(), wt=os.path.join(home, "wt-removed"))
check("a removed item worktree: the agent clone is used", s and read_facts()[3] == CLONE_GIT and k == "")
ITEMS.append(row("g-none", repo="zz"))
r, k, s = vrun("g-none", "true", wt=False)
check("no worktree and no clone: a conclusive answer, no run", r is not None and "no worktree or clone" in " ".join(r) and not s)
bq.agent_repo_path = _saved_arp

LOG.clear(); bq.NODE24 = os.path.join(NO24, "node")
r1, k1, s1 = vrun("g-no-node24", "true"); r2, k2, s2 = vrun("g-no-node24", "true")
check("Node 24 missing: inconclusive, nothing recorded", (r1, k1, s1, r2, k2, s2) == (None, None, False, None, None, False))
check("Node 24 missing: said once in the log", logged("node24 missing at") == 1)
bq.NODE24 = os.path.join(BIN24, "node")

_mm = 'echo "=== later gates on node 24 ==="; echo "=== later gates: node v22.23.5 is not 24 ==="; exit 97'
LOG.clear(); _runs = [vrun("g-wrong-node", _mm) for _ in range(TRIES + 1)]
check("a wrong node: nothing recorded", all(k is None and r is None for r, k, s in _runs))
check("a wrong node: tried again, then it waits", [s for r, k, s in _runs] == [True] * TRIES + [False])
check("the log says why", logged("wrong node for node24; nothing recorded") == TRIES and logged(f"gave up after {TRIES} runs") == 1)
r, k, s = vrun("g-exit97", 'echo "=== later gates on node 24 ==="; exit 97')
check("exit 97 with no node line is a failure", k == "local check-all --from urls (node 24): setup or run failed rc=97")
r, k, s = vrun("g-fail", 'echo "=== later gates on node 22 ==="; echo "failed: urls"; exit 1')
check("a failure is recorded", k == "local check-all --from urls (node 22): urls")

for _id, _then in (("g-moved", "git commit -q --allow-empty -m moved"), ("g-edit", "echo x >> a"), ("g-stray", ": > stray")):
    r, k, s = vrun(_id, facts(_then)); co = read_facts()[0]
    check(f"{_id}: the run changed its checkout, so it is discarded", s and k is None)
    check(f"{_id}: the checkout is removed all the same", co != "" and not os.path.exists(co) and not run_dirs(_id))
r, k, s = vrun("g-pyc", facts("mkdir -p pkg/__pycache__ && : > pkg/__pycache__/m.cpython-313.pyc"))
check("a Python cache left in the checkout is no change", s and k == "")
check("the item branch did not move", g(CLONE, "rev-parse", "item") == HEAD)

r, k, s = vrun("g-behind", "true", base=SIDE)
check("a head without its PR base: conclusive (guard ii)", r is not None and "does not contain its PR base" in " ".join(r) and k is None and not s)
r, k, s = vrun("g-no-base", "true", base="")
check("PR base unknown: inconclusive", (r, k, s) == (None, None, False))
LOG.clear(); r, k, s = vrun("g-base-gone", "true", base="e" * 40)
check("PR base not in the clone: inconclusive, said why", (r, k, s) == (None, None, False) and logged("base=eeeeeeee not fetched yet") == 1)
LOG.clear(); r, k, s = vrun("g-head-gone", "true", head="d" * 40)
check("head not in the clone: inconclusive, said why", (r, k, s) == (None, None, False) and logged("head not in the clone yet") == 1)
r, k, s = vrun("g-last", "true", stopped=("openapi",))
check("no gate after the stop: [] at once, no run", r == [] and k == "" and not s)
r, k, s = vrun("g-unknown-stop", "true", stopped=("lint",))
check("a stop not in check-all.mjs: conclusive", r is not None and "not in check-all.mjs" in " ".join(r) and not s)
r, k, s = vrun("g-old-head", "true", head=BASE, base=BASE)
check("check-all.mjs missing at the head: conclusive", r == ["later gates not verified: scripts/check-all.mjs not readable"] and not s)
check("an id that is not a plain name: no run", bq.verify_later_gates("../g-evil", HEAD, ["protected-regions"]) is None and "../g-evil" not in bq._verify)
check("a head that is not a full SHA: no run", bq.verify_later_gates("g-bad-head", "HEAD", ["protected-regions"]) is None and "g-bad-head" not in bq._verify)

def raises(nxt, b, d): raise RuntimeError("no command today")
bq.later_gates_cmd = raises
r, k, s = vrun("g-raise", None)
check("an error in the run: nothing recorded", s and k is None and logged("the run failed; nothing recorded") == 1 and logged("RuntimeError: no command today") == 1)
check("an error in the run: no checkout left", not run_dirs("g-raise") and g(CLONE, "worktree", "list", "--porcelain").count("worktree ") == 2)

KILLED, STOPPED = [], []
def fake_kill_group(pid):
    KILLED.append(pid)
    try: os.killpg(pid, signal.SIGKILL)
    except OSError: pass
_saved_kill = bq.kill_group; bq.kill_group = fake_kill_group
bq.SETTINGS["later_gates_timeout_s"] = 1
r, k, s = vrun("g-slow", facts("exec tail -f /dev/null"))
check("a run past the time limit is stopped", s and len(KILLED) == 1)
check("and recorded as timed out", k == "local check-all --from urls: timed out")
check("and its folder is removed", not run_dirs("g-slow"))
bq.kill_group = _saved_kill

# the sandboxed path: an agent worktree runs as bark-agent in unit bqv-later-<id> (fakes for sudo and systemd-run)
AGENT_TMP, SUDO, SANDBOX = os.path.join(home, "agent-tmp"), [], []
def fake_sudo_n(args):
    SUDO.append(list(args))
    if args[:2] == ["install", "-d"]: os.makedirs(args[-1], mode=0o700, exist_ok=True)
    if args[:2] == ["-u", bq.AGENT_USER] and args[2:5] == ["rm", "-rf", "--"]: shutil.rmtree(args[5], ignore_errors=True)
    return subprocess.CompletedProcess(args, 0, "", "")
def fake_sandbox_cmd(uid, wt, cmd, prefix="bqa", etherscan=False):
    SANDBOX.append((uid, wt, list(cmd), prefix)); d = os.path.join(AGENT_TMP, uid)
    real = d + wt[len("/tmp"):] if wt.startswith("/tmp/") else wt
    pidfile = shlex.quote(os.path.join(home, "unit.pid"))
    return ["bash", "-c", "echo $$ > " + pidfile + "; cd " + shlex.quote(real) + " && TMPDIR=" + shlex.quote(d) + " exec " + shlex.join(cmd)]
def fake_stop_unit(unit):
    STOPPED.append(unit)
    try: os.killpg(int(open(os.path.join(home, "unit.pid")).read()), signal.SIGKILL)
    except (OSError, ValueError): pass
_bsaved = {k: getattr(bq, k, None) for k in ("later_gates_src", "agent_tmpdir", "_sudo_n", "sandbox_cmd", "stop_unit")}
bq.later_gates_src = lambda id: (WT, True); bq.agent_tmpdir = lambda x: os.path.join(AGENT_TMP, x)
bq._sudo_n = fake_sudo_n; bq.sandbox_cmd = fake_sandbox_cmd; bq.stop_unit = fake_stop_unit
_box = os.path.join(AGENT_TMP, "later-g-box")
r, k, s = vrun("g-box", facts()); f = read_facts()
check("sandboxed: unit later-<id>, prefix bqv, checkout /tmp/wt", SANDBOX[-1:] == [("later-g-box", "/tmp/wt", ["bash", "-c", "export CI=true; " + facts()], "bqv")])
check("sandboxed: a private folder, made first", SUDO[:1] == [["install", "-d", "-m", "700", "-o", bq.AGENT_USER, "-g", bq.AGENT_USER, _box]])
check("sandboxed: the run's folder is its checkout", f[0] == os.path.realpath(_box + "/wt") and f[1:3] == [HEAD, "detached"])
check("sandboxed: never the item's own tmp folder", not os.path.exists(os.path.join(AGENT_TMP, "g-box")))
check("sandboxed: removed as bark-agent afterwards", ["-u", bq.AGENT_USER, "rm", "-rf", "--", _box] in SUDO and not os.path.exists(_box))
check("sandboxed: a pass is recorded", k == "")
r, k, s = vrun("g-box-slow", facts("exec tail -f /dev/null"))
check("sandboxed: past the limit, unit bqv-later-<id> is stopped", STOPPED == ["bqv-later-g-box-slow"] and k == "local check-all --from urls: timed out")
bq.SETTINGS.pop("later_gates_timeout_s", None)
_left = os.path.join(AGENT_TMP, "later-g-box-left", "wt")
g(CLONE, "worktree", "add", "-q", "--detach", _left, BASE); write(_left, "junk.txt", "left by a killed runner")
r, k, s = vrun("g-box-left", facts()); f = read_facts()
check("sandboxed: a checkout a killed runner left is replaced", s and f[1] == HEAD and k == "" and not os.path.exists(os.path.dirname(_left)))
for k_, v_ in _bsaved.items():
    if v_ is not None: setattr(bq, k_, v_)

# the real command end to end, with the fake node and npm on PATH
bq.later_gates_cmd = REAL_CMD; os.environ["PATH"] = BIN22 + ":" + PATH0
open(FAKE_LOG, "w").close()
r, k, s = vrun("g-real", None); fl = open(FAKE_LOG).read().splitlines()
_cwd = [l[4:] for l in fl if l.startswith("cwd ")]
check("real command: both legs ran, from urls", s and gate_runs(fl) == ["bin22 [scripts/check-all.mjs] [--from] [urls]", "bin24 [scripts/check-all.mjs] [--from] [urls]"])
check("real command: both in the fresh checkout", len(_cwd) == 2 and _cwd[0] == _cwd[1] and os.path.basename(os.path.dirname(_cwd[0])).startswith("bq-later-g-real-"))
check("real command: both legs saw the PR base", fl.count(_event) == 2 and fl.count("scope " + BASE) == 2)
check("real command: a pass on both is recorded", k == "")
os.environ.update(FAKE_FAIL_ON="bin24", FAKE_FAIL="urls")
r, k, s = vrun("g-real-24", None)
check("real command: a Node 24 failure is recorded", k == "local check-all --from urls (node 24): urls")
os.environ.pop("FAKE_FAIL_ON"); os.environ.pop("FAKE_FAIL"); os.environ["FAKE_V24"] = "v22.23.5"
LOG.clear(); r, k, s = vrun("g-real-n24", None)
check("real command: a wrong Node 24 records nothing", s and k is None and logged("wrong node for node24") == 1)
os.environ.pop("FAKE_V24"); os.environ["PATH"] = PATH0
check("no checkout of any probe is left", g(CLONE, "worktree", "list", "--porcelain").count("worktree ") == 2 and not run_dirs("g-"))

# ---- H: the review-binding note (bq5-005) ----
GROUP = "H"
URL_H, HEAD_H = "https://github.com/o/r/pull/11", ["b" * 40]
PRS[URL_H] = {"labels": [], "draft": True}
ITEMS.append(row("h1"))
bq.pr_info = lambda url: {"state": "OPEN", "isDraft": PRS[url]["draft"], "labels": [{"name": l} for l in PRS[url]["labels"]], "headRefOid": HEAD_H[0]}
bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
bq.money_item = lambda id, areas=None, head=None: False
bq.m10_seat_on = lambda: False
bq.pr_comment = lambda *a, **k: None
for _k, _v in (("pr", URL_H), ("status", "done"), ("note", "clean after review round 1"), ("reviewed-sha", "a" * 40), ("pushed-sha", "a" * 40)): bq.sset("h1", _k, _v)
bq.sync_merge_label("h1"); _n1 = bq.sget("h1", "note") or ""
check("a head the review never saw: needs-attention", PRS[URL_H]["labels"] == ["needs-attention"])
check("the note names the review and the head", "new commits since the last review (reviewed aaaaaaaa, now bbbbbbbb)" in _n1)
check("the note gives the whole recipe", "deletes state/h1/reviewed-sha and state/h1/ready-sha" in _n1 and "writes the new head into state/h1/pushed-sha" in _n1)
bq.sdel("h1", "reviewed-sha")
bq.sync_merge_label("h1"); _n2 = bq.sget("h1", "note") or ""
check("reviewed-sha gone, pushed-sha older: still needs-attention", PRS[URL_H]["labels"] == ["needs-attention"])
check("the note now names pushed-sha (bq5-005)", "since the runner's last push (state/h1/pushed-sha aaaaaaaa, now bbbbbbbb)" in _n2)
bq.sset("h1", "pushed-sha", HEAD_H[0])
bq.sync_merge_label("h1")
check("the recipe done: ready-to-merge", PRS[URL_H]["labels"] == ["ready-to-merge"])

if fails:
    print(f"FAIL ({len(fails)}): " + "; ".join(fails)); print(f"scratch home kept: {home}"); raise SystemExit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
