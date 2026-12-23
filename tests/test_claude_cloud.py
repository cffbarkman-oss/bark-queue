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
check("defaults: timeout_min is 90 for opus-xhigh headroom",
      bq.DEFAULT_SETTINGS.get("claude_cloud", {}).get("timeout_min") == 90
      and json.load(open(os.path.join(ROOT, "settings.json"))).get("claude_cloud", {}).get("timeout_min") == 90)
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
# fill local lanes to cap: cloud overflow still launches because cloud slots are independent of pool_lanes
for i in range(3):
    rid = f"loc{i}"; running[rid] = item(id=rid); os.makedirs(os.path.join(home, "state", rid), exist_ok=True)
    bq.sset(rid, "execution-backend", "local")
check("overflow: local full still starts cloud (cloud slots independent of pool_lanes)",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=False, local_full=True) is True)
# 12/12 local lanes: cloud overflow still launches up to max_slots
enable(max_slots=4)
running12 = {}
for i in range(12):
    rid = f"loc12-{i}"; running12[rid] = item(id=rid); os.makedirs(os.path.join(home, "state", rid), exist_ok=True)
    bq.sset(rid, "execution-backend", "local")
check("overflow: local 12/12 still launches cloud overflow",
      bq.cloud_overflow_ready(ok, running12, "pool1", 12, host_held=False, local_full=True) is True)
for i in range(4):
    cid = f"cld12-{i}"; running12[cid] = item(id=cid); os.makedirs(os.path.join(home, "state", cid), exist_ok=True)
    bq.sset(cid, "execution-backend", "cloud")
check("overflow: local 12/12 refuses cloud once max_slots is reached",
      bq.cloud_overflow_ready(ok, running12, "pool1", 12, host_held=False, local_full=True) is False)
# host_guard with 2 local of 3: cloud may start
enable(max_slots=4)
running = {"loc0": item(id="loc0"), "loc1": item(id="loc1")}
for rid in running:
    os.makedirs(os.path.join(home, "state", rid), exist_ok=True); bq.sset(rid, "execution-backend", "local")
check("overflow: host_guard with 2/3 local lanes starts cloud",
      bq.cloud_overflow_ready(ok, running, "pool1", 3, host_held=True, local_full=False) is True)
# mark a cloud item and check pool_view: used counts local lanes only
os.makedirs(os.path.join(home, "state", "cld1"), exist_ok=True); bq.sset("cld1", "execution-backend", "cloud")
running["cld1"] = item(id="cld1")
view = bq.pool_view(running)
pv = next(iter(view.values()))
check("pool_view: used is local lanes only; cloud_used is separate",
      pv["used"] == 2 and pv["cloud_used"] == 1 and pv["local_used"] == 2)
# max_slots
enable(max_slots=1)
check("overflow: cloud max_slots cap",
      bq.cloud_overflow_ready(ok, running, "pool1", 8, host_held=True, local_full=False) is False)
src_status = open(os.path.join(ROOT, "bqlib", "status.py"), encoding="utf-8").read()
check("overflow: start loop only cloud-starts items that passed overlap/PR/pause gates",
      "passed_gates and pool == \"claude\"" in src_status)
check("overflow: cloud items do not consume local pool_used",
      "if prov == \"claude\" and cloud_item(i): continue" in src_status)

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
check("launch: argv order is --model opus --effort xhigh --environment <id> --cloud <prompt>",
      cmd[1:] == ["--model", "opus", "--effort", "xhigh", "--environment", "env_bark_opus", "--cloud", prompt])
check("launch: --cloud is immediately followed by the prompt",
      cmd[cmd.index("--cloud") + 1] == prompt and cmd.index("--model") < cmd.index("--cloud")
      and cmd.index("--effort") < cmd.index("--cloud") and cmd.index("--environment") < cmd.index("--cloud"))
cmd_h = bq.cloud_launch_cmd(prompt, effort="high", environment_id="")
check("launch: high effort allowed; no --environment when empty",
      cmd_h[cmd_h.index("--effort") + 1] == "high" and "--environment" not in cmd_h)
check("launch: argv order without environment is --model opus --effort high --cloud <prompt>",
      cmd_h[1:] == ["--model", "opus", "--effort", "high", "--cloud", prompt])
fu = bq.cloud_followup_cmd("session_abc", "STOP immediately, do not push further commits.")
check("follow-up: claude -p --cloud <sid> --output-format json",
      fu[1] == "-p" and "--cloud" in fu and "session_abc" in fu and fu[-2:] == ["--output-format", "json"])
env = bq.cloud_launch_env({"name": "pool2", "config_dir": "/home/bark-agent/.claude-pool2"}, effort="xhigh")
check("launch env: CLAUDE_CONFIG_DIR pool isolation", env.get("CLAUDE_CONFIG_DIR") == "/home/bark-agent/.claude-pool2")
check("launch env: ANTHROPIC_MODEL=opus and effort pin",
      env.get("ANTHROPIC_MODEL") == "opus" and env.get("CLAUDE_CODE_EFFORT_LEVEL") == "xhigh")
env1 = bq.cloud_launch_env({"name": "pool1", "config_dir": None}, effort="high")
check("launch env: first pool does not invent a CLAUDE_CONFIG_DIR", "CLAUDE_CONFIG_DIR" not in env1 or not env1.get("CLAUDE_CONFIG_DIR"))
_saved_oauth = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "setup-token-inference-only"
try:
    env_oauth1 = bq.cloud_launch_env({"name": "pool1", "config_dir": None}, effort="high")
    env_oauth2 = bq.cloud_launch_env({"name": "pool2", "config_dir": "/home/bark-agent/.claude-pool2"}, effort="xhigh")
    check("launch env: pool1 always unsets CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN" not in env_oauth1)
    check("launch env: pool2 always unsets CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN" not in env_oauth2)
finally:
    if _saved_oauth is None: os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    else: os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = _saved_oauth
model, effort = bq.cloud_effort(item(model="sonnet-xhigh"), bq.item_runner(item(model="sonnet-xhigh")))
check("cloud_effort: C3 sonnet-xhigh still launches opus", model == "opus" and effort == "xhigh")
model, effort = bq.cloud_effort(item(model="sonnet"), bq.item_runner(item(model="sonnet")))
check("cloud_effort: C2 sonnet still launches opus, never sonnet", model == "opus" and "sonnet" not in model)
check("parse session_id", bq.parse_session_id("started session_abc-123 on cloud") == "session_abc-123")
check("parse cse_ id", bq.parse_session_id("id cse_ZZ9") == "cse_ZZ9")
check("done trailer exact line", bq.has_done_trailer("fix\n\nBark-Cloud-Done: implement\n") is True)
check("done trailer missing", bq.has_done_trailer("fix without trailer") is False)

# ---- PTY launch: claude 2.1.354 requires an interactive terminal ----
import bqlib.claude_cloud as cc_pty
pty_dir = tempfile.mkdtemp(prefix="bqcloud-pty-")
def _write_pty_script(name, body):
    path = os.path.join(pty_dir, name)
    open(path, "w").write("#!/usr/bin/env python3\n" + body)
    os.chmod(path, 0o755)
    return path

ok_script = _write_pty_script("ok.py", """
import os, sys
if not (os.isatty(0) and os.isatty(1) and os.isatty(2)):
    sys.stderr.write("Error: --cloud requires an interactive terminal\\n"); sys.exit(1)
sys.stdout.write("started session_pty-42\\nhttps://claude.ai/code/session_pty-42\\n")
sys.exit(0)
""")
eio_script = _write_pty_script("eio.py", """
import os, sys
sys.stdout.write("eio-child session_eio-9 https://claude.ai/code/session_eio-9\\n")
sys.stdout.flush()
os._exit(0)
""")
hang_script = _write_pty_script("hang.py", """
import os, sys, time
sys.stdout.write("hanging session_hang\\n"); sys.stdout.flush()
time.sleep(30)
""")
fail_script = _write_pty_script("fail.py", """
import os, sys
if not (os.isatty(0) and os.isatty(1)):
    sys.stderr.write("Error: --cloud requires an interactive terminal\\n"); sys.exit(1)
sys.stderr.write("cloud launch failed\\n"); sys.exit(2)
""")

rc, out = cc_pty.run_cloud_pty([ok_script], timeout=5)
check("pty: normal exit captures combined TTY output",
      rc == 0 and "session_pty-42" in out and "https://claude.ai/code/session_pty-42" in out)
check("pty: child sees an interactive terminal", "interactive terminal" not in out)

rc, out = cc_pty.run_cloud_pty([eio_script], timeout=5)
check("pty: EIO on child exit still returns captured output",
      rc == 0 and "session_eio-9" in out and "claude.ai/code/session_eio-9" in out)

t0 = time.time()
timed_out = False
try:
    cc_pty.run_cloud_pty([hang_script], timeout=0.6)
except subprocess.TimeoutExpired:
    timed_out = True
elapsed = time.time() - t0
# hang.py sleeps 30s; a leaked child would still be running after cleanup
leftover = subprocess.run(["pgrep", "-f", hang_script], capture_output=True, text=True)
check("pty: timeout raises TimeoutExpired", timed_out is True)
check("pty: timeout cleanup finishes promptly", elapsed < 8)
check("pty: timeout reaps the child (no leftover hang.py)", leftover.returncode != 0 or hang_script not in (leftover.stdout or ""))

real_claude = cc_pty.CLAUDE
cc_pty.CLAUDE = ok_script
try:
    sid, launch_out = cc_pty.launch_cloud_session(ok, pty_dir, "pty launch prompt", "high")
    check("pty: launch_cloud_session parses session id from PTY output", sid == "session_pty-42")
    check("pty: launch_cloud_session keeps claude.ai/code URL in captured output",
          "https://claude.ai/code/session_pty-42" in launch_out)
finally:
    cc_pty.CLAUDE = real_claude

cc_pty.CLAUDE = fail_script
try:
    sid, launch_out = cc_pty.launch_cloud_session(ok, pty_dir, "pty launch prompt", "high")
    check("pty: failed PTY launch without a session id returns empty sid", sid == "" and "cloud launch failed" in launch_out)
finally:
    cc_pty.CLAUDE = real_claude

# Direct EIO path: _read_pty_chunk must treat errno.EIO as EOF rather than raising.
import errno as _errno
class _EioOnce:
    def __init__(self): self.n = 0
    def read(self, fd, n):
        self.n += 1
        raise OSError(_errno.EIO, "Input/output error")
real_os_read = os.read
probe = _EioOnce()
os.read = probe.read
try:
    check("pty: OSError EIO from master read is treated as EOF", cc_pty._read_pty_chunk(0) == b"")
finally:
    os.read = real_os_read

shutil.rmtree(pty_dir, ignore_errors=True)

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
cancel_calls = []
real_cancel = cc.cancel_cloud_session
cc.cancel_cloud_session = lambda sid, pool=None, wt=None: cancel_calls.append(sid) or True
cc.send_cloud_followup = lambda *a, **k: True
# run_cloud_implement uses DRY from claude_cloud module
res, why = bq.run_cloud_implement(ok, wt, "main", "queue/c4-ok", "prompt", bq.item_runner(ok))
check("timeout: fallback_to_local_on_timeout returns fallback", res == "fallback")
check("timeout: fallback writes cloud-fallback and local backend",
      (bq.sget("c4-ok", "cloud-fallback") or "") == "timeout" and bq.sget("c4-ok", "execution-backend") == "local")
check("timeout: cancels the remote cloud session before local fallback", cancel_calls == ["session_timeout"])
# cancel_cloud_session itself sends the STOP follow-up
follow_calls = []
cc.cancel_cloud_session = real_cancel
cc.send_cloud_followup = lambda sid, msg, pool=None, wt=None: follow_calls.append((sid, msg)) or True
check("timeout: cancel_cloud_session sends STOP follow-up",
      cc.cancel_cloud_session("session_timeout") is True and follow_calls == [("session_timeout", cc.STOP_FOLLOWUP)])
check("timeout: cancel_cloud_session is a no-op without a session id", cc.cancel_cloud_session("") is False)
cc.launch_cloud_session = real_launch
cc.poll_cloud_completion = real_poll
cc.push_seed_branch = real_push
cc.cancel_cloud_session = real_cancel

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

# ---- safe.directory on seed push / ls-remote, and failure logging ----
safe_cmds = []
class _SafeR:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err
real_cc_sh, real_cc_log = cc.sh, cc.log
def rec_safe_sh(cmd, **k):
    safe_cmds.append(list(cmd))
    if cmd[-4:] == ["push", "-u", "origin", "queue/c4-ok"] or (len(cmd) >= 4 and cmd[-4] == "push"):
        return _SafeR(0)
    return _SafeR(0, "a" * 40 + "\trefs/heads/queue/c4-ok\n")
cc.sh = rec_safe_sh
try:
    sha_safe = cc.remote_branch_sha(wt, "queue/c4-ok")
    pushed_safe = cc.push_seed_branch(wt, "queue/c4-ok")
finally:
    cc.sh = real_cc_sh
real_wt = os.path.realpath(wt)
ls_cmd = next((c for c in safe_cmds if "ls-remote" in c), [])
push_cmd = next((c for c in safe_cmds if "push" in c), [])
check("ls-remote: remote_branch_sha passes -c safe.directory=<realpath>",
      sha_safe == "a" * 40
      and ls_cmd[:5] == ["git", "-c", f"safe.directory={real_wt}", "-C", wt]
      and "ls-remote" in ls_cmd)
check("seed push: push_seed_branch passes -c safe.directory=<realpath>",
      pushed_safe is True
      and push_cmd[:5] == ["git", "-c", f"safe.directory={real_wt}", "-C", wt]
      and push_cmd[-4:] == ["push", "-u", "origin", "queue/c4-ok"])
src_cloud = open(os.path.join(ROOT, "bqlib", "claude_cloud.py"), encoding="utf-8").read()
check("claude_cloud.py has no raw sh(['git', '-C'...]) without safe.directory",
      'sh(["git", "-C"' not in src_cloud and "safe.directory=" in src_cloud)

fail_logs = []
def fail_push_sh(cmd, **k):
    return _SafeR(128, "", "fatal: detected dubious ownership in repository at '" + wt + "'\n")
cc.sh = fail_push_sh
cc.log = lambda m: fail_logs.append(str(m))
try:
    push_failed = cc.push_seed_branch(wt, "queue/c4-ok")
finally:
    cc.sh, cc.log = real_cc_sh, real_cc_log
check("seed push: non-zero git exit returns False", push_failed is False)
check("seed push: failure logs the git stderr/stdout tail",
      any("dubious ownership" in m and "queue/c4-ok" in m for m in fail_logs))

# disabled default: overflow_ready is false even if host held
bq.SETTINGS["claude_cloud"] = {"enabled": False}
check("disabled: overflow_ready is false (zero live behaviour change)",
      bq.cloud_overflow_ready(ok, {}, "pool1", 3, host_held=True, local_full=True) is False)

shutil.rmtree(home, ignore_errors=True)
shutil.rmtree(scratch, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_claude_cloud: all probes pass")
