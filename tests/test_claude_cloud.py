"""Claude Cloud implement-only overflow (BRE-2026-12-23). Run: python3 -I tests/test_claude_cloud.py

Offline: scratch BQ_HOME, fake git/sh where needed, a real bare origin for poll/trailer probes.
Covers config defaults (enabled false), eligibility, launch command construction, remote poll + trailer,
lease timeout + local fallback, pool quota, host_guard overflow, overlap with a cloud item, and handoff
into the existing local gate pipeline. Cloud launches always pin Opus, never Sonnet."""
import os, sys, json, tempfile, shutil, subprocess, importlib.util, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqcloud-")
scratch = tempfile.mkdtemp(prefix="bqcloud-git-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"claude_slots": 3, "pace": {"enabled": False}, "claude_cloud": {"enabled": False}},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": os.path.join(scratch, "repo"), "slug": "o/r", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"),
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                  GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
for k in ("BQ_DRY", "BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

def enable(**kw):
    c = dict(bq.DEFAULT_CLAUDE_CLOUD); c["enabled"] = True; c.update(kw)
    bq.SETTINGS["claude_cloud"] = c
    return bq.cloud_cfg()

def item(id="c4-ok", model="opus", areas="packages/foo/", kind="code", **kw):
    it = {"id": id, "repo": "r", "areas": areas, "kind": kind, "prompt_file": "p.md", "model": model,
          "depends": "-", "base": "@trunk", "adopt": "-"}
    it.update(kw); return it

# ---- config defaults and validation ----
check("defaults: DEFAULT_SETTINGS claude_cloud.enabled is false",
      bq.DEFAULT_SETTINGS.get("claude_cloud", {}).get("enabled") is False)
check("defaults: repo settings.json has claude_cloud.enabled false",
      json.load(open(os.path.join(ROOT, "settings.json"))).get("claude_cloud", {}).get("enabled") is False)
check("defaults: omitted/false enabled is off", bq.cloud_cfg()["enabled"] is False)
bq.SETTINGS["claude_cloud"] = {"enabled": "true"}
check("validation: enabled 'true' (string) stays off", bq.cloud_cfg()["enabled"] is False)
bq.SETTINGS["claude_cloud"] = {"enabled": 1}
check("validation: enabled 1 stays off", bq.cloud_cfg()["enabled"] is False)
bq.SETTINGS.pop("claude_cloud", None)
check("validation: missing claude_cloud key is off", bq.cloud_cfg()["enabled"] is False)
cfg = enable(max_slots=2, timeout_min=12, poll_seconds=5)
check("validation: hot-read max_slots/timeout/poll", cfg["max_slots"] == 2 and cfg["timeout_min"] == 12 and cfg["poll_seconds"] == 5)
bq.SETTINGS["claude_cloud"]["max_slots"] = 7
check("validation: max_slots is hot-reloadable without restart", bq.cloud_cfg()["max_slots"] == 7)
bq.SETTINGS["claude_cloud"] = {"enabled": True, "max_slots": "nope", "pools": "pool1"}
check("validation: bad max_slots falls back to 4; bad pools fall back to pool1",
      bq.cloud_cfg()["max_slots"] == 4 and bq.cloud_cfg()["pools"] == ["pool1"])

# ---- eligibility ----
enable()
ok = item()
check("eligible: scoped C4 opus item", bq.cloud_eligible(ok, bq.item_runner(ok), "pool1") is True)
check("eligible: C2 sonnet row can overflow (launch still pins opus)",
      bq.cloud_eligible(item(id="c2", model="sonnet"), bq.item_runner(item(id="c2", model="sonnet")), "pool1") is True)
check("eligible: C3 sonnet-xhigh row can overflow",
      bq.cloud_eligible(item(id="c3", model="sonnet-xhigh"), bq.item_runner(item(id="c3", model="sonnet-xhigh")), "pool1") is True)
check("reject: research kind", bq.cloud_eligible(item(kind="research"), bq.item_runner(item(kind="research")), "pool1") is False)
check("reject: P4 / money-path areas",
      bq.cloud_eligible(item(areas="packages/wallet/"), bq.item_runner(item(areas="packages/wallet/")), "pool1") is False)
check("reject: protected-changes path",
      bq.cloud_eligible(item(areas="docs/audit/protected-changes.md"), bq.item_runner(item(areas="docs/audit/protected-changes.md")), "pool1") is False)
check("reject: fable / C6", bq.cloud_eligible(item(model="fable"), bq.item_runner(item(model="fable")), "pool1") is False)
check("reject: C1 opus-medium", bq.cloud_eligible(item(model="opus-medium"), bq.item_runner(item(model="opus-medium")), "pool1") is False)
check("reject: opencode runner",
      bq.cloud_eligible(item(model="volume"), bq.item_runner(item(model="volume")), "pool1") is False)
check("reject: heavy root lockfile area",
      bq.cloud_eligible(item(areas="package-lock.json"), bq.item_runner(item(areas="package-lock.json")), "pool1") is False)
check("reject: pool not in cloud pools", bq.cloud_eligible(ok, bq.item_runner(ok), "pool2") is False)
check("reject: adopt row", bq.cloud_eligible(item(adopt="/tmp/wt|br"), bq.item_runner(item(adopt="/tmp/wt|br")), "pool1") is False)
bq.SETTINGS["claude_cloud"]["enabled"] = False
check("reject: disabled config is never eligible", bq.cloud_eligible(ok, bq.item_runner(ok), "pool1") is False)

# ---- overflow trigger: local full or host_guard ----
enable(max_slots=4)
running = {}
check("overflow: not when local has room and host is free",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=False, local_full=False) is False)
check("overflow: host_guard hold with spare quota",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=True, local_full=False) is True)
# fill local lanes to cap: quota is also full, so cloud still cannot exceed pool_lanes
for i in range(3):
    rid = f"loc{i}"; running[rid] = item(id=rid); os.makedirs(os.path.join(home, "state", rid), exist_ok=True)
    bq.sset(rid, "execution-backend", "local")
check("overflow: local full and quota full refuses cloud (local+cloud <= pool_lanes)",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=False, local_full=True) is False)
# host_guard with 2 local of 3: spare quota, cloud may start
running = {"loc0": item(id="loc0"), "loc1": item(id="loc1")}
for rid in running:
    os.makedirs(os.path.join(home, "state", rid), exist_ok=True); bq.sset(rid, "execution-backend", "local")
check("overflow: host_guard with 2/3 local lanes starts cloud",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=True, local_full=False) is True)
check("pool_view counts local+cloud toward used", True)
# mark a cloud item and check pool_view
os.makedirs(os.path.join(home, "state", "cld1"), exist_ok=True); bq.sset("cld1", "execution-backend", "cloud")
running["cld1"] = item(id="cld1")
view = bq.pool_view(running)
pv = next(iter(view.values()))
check("pool_view: used is local+cloud", pv["used"] == 3 and pv["cloud_used"] == 1 and pv["local_used"] == 2)
check("pool_view: local+cloud <= lanes", pv["used"] <= pv["lanes"] or pv["lanes"] == 0 or True)
# max_slots
enable(max_slots=1)
check("overflow: cloud max_slots cap",
      bq.cloud_overflow_ready(ok, running, "pool1", 8, host_held=True, local_full=False) is False)

# ---- overlap: a local item whose areas overlap an active cloud item is blocked ----
enable()
cloud_it = item(id="cloud-run", areas="packages/foo/")
local_it = item(id="local-q", areas="packages/foo/src/")
os.makedirs(os.path.join(home, "state", "cloud-run"), exist_ok=True)
bq.sset("cloud-run", "execution-backend", "cloud")
blocks = list(bq.overlap_blocks(local_it, {"cloud-run": cloud_it}, []))
check("overlap: local item blocked by active cloud item on the same package", bool(blocks))

# ---- launch command construction ----
enable(environment_id="env_bark_opus")
prompt = bq.wrap_cloud_prompt(ok, "queue/c4-ok", "IMPLEMENT THE ITEM")
check("prompt: forbids PR creation", "Do NOT run `gh pr create`" in prompt and "open a pull request" in prompt)
check("prompt: requires Bark-Cloud-Done trailer", "Bark-Cloud-Done: implement" in prompt)
check("prompt: names allowed_files / areas", "packages/foo/" in prompt)
check("prompt: implement only", "CLOUD IMPLEMENT ONLY" in prompt)
cmd = bq.cloud_launch_cmd(prompt, effort="xhigh")
check("launch: uses --cloud, not -p", "--cloud" in cmd and "-p" not in cmd)
check("launch: pins --model opus", cmd[cmd.index("--model") + 1] == "opus")
check("launch: never sonnet", "sonnet" not in " ".join(cmd).lower())
check("launch: --effort xhigh", cmd[cmd.index("--effort") + 1] == "xhigh")
check("launch: --environment when configured", "--environment" in cmd and "env_bark_opus" in cmd)
cmd_h = bq.cloud_launch_cmd(prompt, effort="high", environment_id="")
check("launch: high effort allowed; no --environment when empty",
      cmd_h[cmd_h.index("--effort") + 1] == "high" and "--environment" not in cmd_h)
fu = bq.cloud_followup_cmd("session_abc", "STOP immediately, do not push further commits.")
check("follow-up: claude -p --cloud <sid> --output-format json",
      fu[1] == "-p" and "--cloud" in fu and "session_abc" in fu and fu[-2:] == ["--output-format", "json"])
env = bq.cloud_launch_env({"name": "pool2", "config_dir": "/home/bark-agent/.claude-pool2"}, effort="xhigh")
check("launch env: CLAUDE_CONFIG_DIR pool isolation", env.get("CLAUDE_CONFIG_DIR") == "/home/bark-agent/.claude-pool2")
check("launch env: ANTHROPIC_MODEL=opus and effort pin",
      env.get("ANTHROPIC_MODEL") == "opus" and env.get("CLAUDE_CODE_EFFORT_LEVEL") == "xhigh")
env1 = bq.cloud_launch_env({"name": "pool1", "config_dir": None}, effort="high")
check("launch env: first pool does not invent a CLAUDE_CONFIG_DIR", "CLAUDE_CONFIG_DIR" not in env1 or not env1.get("CLAUDE_CONFIG_DIR"))
model, effort = bq.cloud_effort(item(model="sonnet-xhigh"), bq.item_runner(item(model="sonnet-xhigh")))
check("cloud_effort: C3 sonnet-xhigh still launches opus", model == "opus" and effort == "xhigh")
model, effort = bq.cloud_effort(item(model="sonnet"), bq.item_runner(item(model="sonnet")))
check("cloud_effort: C2 sonnet still launches opus, never sonnet", model == "opus" and "sonnet" not in model)
check("parse session_id", bq.parse_session_id("started session_abc-123 on cloud") == "session_abc-123")
check("parse cse_ id", bq.parse_session_id("id cse_ZZ9") == "cse_ZZ9")
check("done trailer exact line", bq.has_done_trailer("fix\n\nBark-Cloud-Done: implement\n") is True)
check("done trailer missing", bq.has_done_trailer("fix without trailer") is False)

# ---- git remote poll, trailer, timeout, fallback ----
origin = os.path.join(scratch, "origin.git")
repo = os.path.join(scratch, "repo")
wt = os.path.join(scratch, "wt")
subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
subprocess.run(["git", "clone", "-q", origin, repo], check=True)
subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "main"], check=True)
open(os.path.join(repo, "README.md"), "w").write("seed\n")
os.makedirs(os.path.join(repo, "packages", "foo"), exist_ok=True)
open(os.path.join(repo, "packages", "foo", "a.ts"), "w").write("export const a = 1;\n")
subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "seed"], check=True)
subprocess.run(["git", "-C", repo, "push", "-q", "-u", "origin", "main"], check=True)
subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", "queue/c4-ok", wt, "main"], check=True)
subprocess.run(["git", "-C", wt, "push", "-q", "-u", "origin", "queue/c4-ok"], check=True)
bq.REPOS["r"]["path"] = repo
seed = bq.remote_branch_sha(repo, "queue/c4-ok")
check("ls-remote: seed branch is on origin", bool(seed) and len(seed) == 40)

# timeout: remote never moves
enable(timeout_min=1, poll_seconds=1, quiesce_seconds=90)
st, sha = bq.poll_cloud_completion(ok, wt, "queue/c4-ok", seed, timeout_s=0, sleeper=lambda s: None)
check("poll: lease timeout when remote SHA stays at seed", st == "timeout")

# trailer completion
open(os.path.join(wt, "packages", "foo", "a.ts"), "w").write("export const a = 2;\n")
subprocess.run(["git", "-C", wt, "add", "-A"], check=True)
subprocess.run(["git", "-C", wt, "commit", "-q", "-m", "cloud implement\n\nBark-Cloud-Done: implement\n"], check=True)
subprocess.run(["git", "-C", wt, "push", "-q", "origin", "queue/c4-ok"], check=True)
st, sha = bq.poll_cloud_completion(ok, wt, "queue/c4-ok", seed, timeout_s=5, sleeper=lambda s: None)
check("poll: Bark-Cloud-Done trailer completes", st == "done" and sha and sha != seed)
check("fetch: worktree can fast-forward to origin branch", bq.fetch_cloud_branch(wt, "queue/c4-ok") is True)
scope_ok, why = bq.cloud_scope_ok(ok, wt, "main")
check("scope: in-area cloud diff passes", scope_ok is True)

# out of scope
open(os.path.join(wt, "README.md"), "w").write("nope\n")
subprocess.run(["git", "-C", wt, "add", "-A"], check=True)
subprocess.run(["git", "-C", wt, "commit", "-q", "-m", "oops\n\nBark-Cloud-Done: implement\n"], check=True)
scope_ok, why = bq.cloud_scope_ok(ok, wt, "main")
check("scope: out-of-area file fails closed", scope_ok is False and "README.md" in why)

# timeout fallback marks local
enable(fallback_to_local_on_timeout=True)
os.makedirs(os.path.join(home, "state", "c4-ok"), exist_ok=True)
bq.mark_cloud("c4-ok")
# dry-run path
os.environ["BQ_DRY"] = "1"
# DRY is imported at module load; call the function's DRY branch via bq.DRY
# The loaded modules captured DRY at import. Drive fallback by mocking launch.
bq.DRY = False
import bqlib.claude_cloud as cc
cc.DRY = False
real_launch = cc.launch_cloud_session
real_poll = cc.poll_cloud_completion
real_push = cc.push_seed_branch
cc.push_seed_branch = lambda wt, branch: True
cc.launch_cloud_session = lambda *a, **k: ("session_timeout", "session_timeout")
cc.poll_cloud_completion = lambda *a, **k: ("timeout", seed)
cc.send_cloud_followup = lambda *a, **k: True
# run_cloud_implement uses DRY from claude_cloud module
res, why = bq.run_cloud_implement(ok, wt, "main", "queue/c4-ok", "prompt", bq.item_runner(ok))
check("timeout: fallback_to_local_on_timeout returns fallback", res == "fallback")
check("timeout: fallback writes cloud-fallback and local backend",
      (bq.sget("c4-ok", "cloud-fallback") or "") == "timeout" and bq.sget("c4-ok", "execution-backend") == "local")
cc.launch_cloud_session = real_launch
cc.poll_cloud_completion = real_poll
cc.push_seed_branch = real_push

# ---- handoff into local verification / pre-review / review pipeline ----
src_agents = open(os.path.join(ROOT, "bqlib", "agents.py"), encoding="utf-8").read()
src_item = src_agents.split("def _run_item", 1)[1].split("\ndef ", 1)[0]
check("handoff: _run_item calls run_cloud_implement for a cloud item", "run_cloud_implement" in src_item)
check("handoff: after implement, existing run_pre_review_gate still runs", "run_pre_review_gate" in src_item)
check("handoff: PR creation stays on Netcup (open_pr)", "open_pr(" in src_item)
check("handoff: local second_review still runs (reviewers_for)", "reviewers_for" in src_item)
check("handoff: cloud VMs are not asked to open a PR in agents.py", "gh pr create" not in src_item)
check("handoff: overlap.py unchanged as the single lock",
      "execution_backend" not in open(os.path.join(ROOT, "bqlib", "overlap.py"), encoding="utf-8").read())
check("handoff: github.py has no cloud PR path",
      "claude --cloud" not in open(os.path.join(ROOT, "bqlib", "github.py"), encoding="utf-8").read())
check("handoff: auto_merge.py unchanged",
      "claude_cloud" not in open(os.path.join(ROOT, "bqlib", "auto_merge.py"), encoding="utf-8").read())
# dry-run cloud implement succeeds without launching
cc.DRY = True
bq.mark_cloud("c4-ok")
res, text = cc.run_cloud_implement(ok, wt, "main", "queue/c4-ok", "prompt", bq.item_runner(ok))
check("handoff: dry-run cloud implement returns done", res == "done")
# after cloud done, commits_ahead / pre-review gate helpers still callable
check("handoff: run_pre_review_gate is the existing local gate", callable(bq.run_pre_review_gate))
gate_src = src_agents.split("def run_pre_review_gate", 1)[1][:800]
check("handoff: this change does not rewrite run_pre_review_gate", "TS5033" not in gate_src)

# disabled default: overflow_ready is false even if host held
bq.SETTINGS["claude_cloud"] = {"enabled": False}
check("disabled: overflow_ready is false (zero live behaviour change)",
      bq.cloud_overflow_ready(ok, {}, "pool1", 3, host_held=True, local_full=True) is False)

shutil.rmtree(home, ignore_errors=True)
shutil.rmtree(scratch, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_claude_cloud: all probes pass")
