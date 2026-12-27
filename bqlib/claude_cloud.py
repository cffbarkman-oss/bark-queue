"""bqlib/claude_cloud.py: Claude Cloud implement-only overflow backend (BRE-2026-12-23).

Off unless settings.claude_cloud.enabled is exactly true. Cloud VMs run the implement phase only: they never open a PR.
Netcup keeps the lock, polls origin for the Bark-Cloud-Done: implement trailer, then runs the existing local gates.
Cloud launches always pin Opus (never Sonnet). Design: docs/howto.d/pr-bq-d-claude-cloud.md."""
import os, re, time, subprocess, errno, select, signal, pty
from bqlib.common import DRY, P
from bqlib.settings import REPOS, cloud_cfg, current_pool, log, scrub
from bqlib.state import item_pool, sget, sset
from bqlib.tsv import kind_of
from bqlib.github import git, sh
from bqlib.overlap import file_in_area
from bqlib.models import item_runner, money_path_class, p4_money_areas, run_effort

CLAUDE = os.path.expanduser("~/.local/bin/claude")
CLOUD_DONE_TRAILER = "Bark-Cloud-Done: implement"
CLOUD_BACKEND = "cloud"
SESSION_RE = re.compile(r"\b((?:session|cse)_[A-Za-z0-9_-]+)\b")
CLASS_BY_KEY = {
    "easy": "C1", "opus-medium": "C1", "sonnet-medium": "C1", "simple": "C1", "standard": "C1", "volume": "C1", "hard": "C1",
    "sonnet": "C2",
    "sonnet-xhigh": "C3",
    "opus": "C4", "opus-xhigh": "C4",
    "money-astra": "C5", "astra": "C5",
    "fable": "C6", "money-astra-c6": "C6",
}
SCOPED_PREFIXES = ("packages/", "apps/", "scripts/", "docs/")
HEAVY_MARKERS = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "tsconfig.json", "tsconfig.", ".github/", "programs/")
PROTECTED_MARKERS = ("protected-regions.json", "protected-changes", "docs/audit/protected-changes")
STOP_FOLLOWUP = "STOP immediately, do not push further commits."

def cloud_item(id):
    """True when this item was dispatched onto the Claude Cloud implement backend."""
    return (sget(id, "execution-backend") or "").strip() == CLOUD_BACKEND

def mark_cloud(id):
    sset(id, "execution-backend", CLOUD_BACKEND)

def mark_local(id):
    sset(id, "execution-backend", "local")

def item_class(it):
    """C1-C6 from the row's model key and P4 areas. Unknown keys are '' (fail closed for cloud)."""
    r = item_runner(it) or {}
    key = str(r.get("retired_from") if r.get("retired_from") == "fable" else (r.get("key") or it.get("model") or ""))
    cls = CLASS_BY_KEY.get(key, "")
    if money_path_class(it) == 6: return "C6"
    if money_path_class(it) == 5: return "C5"
    return cls

def cloud_effort(it, runner=None):
    """(model, effort) for a cloud launch. Always Opus; never Sonnet. Effort follows the item, capped at xhigh."""
    runner = runner or item_runner(it) or {}
    effort, _why = run_effort(it.get("id", ""), runner) if runner else (None, "")
    effort = str(effort or runner.get("effort") or "high").strip().lower()
    if effort not in ("high", "xhigh"): effort = "xhigh" if "xhigh" in str(runner.get("key") or it.get("model") or "") else "high"
    if effort not in ("high", "xhigh"): effort = "high"
    return "opus", effort

def _areas(it):
    return [a.strip() for a in str(it.get("areas") or "").split(",") if a.strip()]

def scoped_package_item(it):
    """True when every declared area sits under packages/, apps/, scripts/ or docs/ and none is a heavy root build path."""
    areas = _areas(it)
    if not areas: return False
    for a in areas:
        low = a.lower()
        if any(m in low for m in HEAVY_MARKERS): return False
        if a in (".", "./", "*") or a.startswith(".github"): return False
        if not any(a == p.rstrip("/") or a.startswith(p) for p in SCOPED_PREFIXES): return False
    return True

def protected_item(it):
    """True when the row is P4/money-path, C5/C6, or names a protected-region / protected-changes path."""
    if p4_money_areas(it.get("areas")): return True
    if money_path_class(it) in (5, 6): return True
    blob = ",".join(_areas(it)).lower()
    return any(m in blob for m in PROTECTED_MARKERS)

def remote_base_ok(it):
    """@trunk / main / empty bases are remote. Any other base must already exist on origin (checked at launch)."""
    base = str(it.get("base") or "").strip()
    return base in ("", "-", "@trunk", "main") or bool(base)

def cloud_eligible(it, runner=None, pool_name=None):
    """True when this row may run its implement phase on Claude Cloud. Fail closed on every doubt."""
    cfg = cloud_cfg()
    if not cfg["enabled"]: return False
    runner = runner or item_runner(it)
    if not runner or runner.get("runner") != "claude": return False
    model = str(runner.get("model") or "").lower()
    if "fable" in model or "haiku" in model or runner.get("retired_from") == "fable": return False
    pool_name = pool_name or (item_pool(it.get("id", "")).get("name") if it.get("id") else None) or "pool1"
    if pool_name not in cfg["pools"]: return False
    kind = kind_of(it)
    if kind in cfg["deny_kinds"] or kind == "research": return False
    if it.get("adopt") not in ("-", "", None): return False
    if cfg["deny_protected"] and protected_item(it): return False
    cls = item_class(it)
    if cls not in cfg["allowed_classes"]: return False
    if not scoped_package_item(it): return False
    if not remote_base_ok(it): return False
    return True

def wrap_cloud_prompt(it, branch, prompt):
    """The cloud task text: implement only, no PR, allowed_files boundary, Bark-Cloud-Done trailer, then push."""
    areas = ", ".join(_areas(it)) or "(none)"
    return (
        "CLOUD IMPLEMENT ONLY. You are running in an Anthropic-hosted Claude Cloud VM as an implement-only overflow worker.\n"
        "Hard rules:\n"
        f"- Stay strictly inside these allowed_files / areas: {areas}\n"
        "- Do NOT run `gh pr create`, `gh pr`, or open a pull request. PR creation stays on Netcup.\n"
        "- Do NOT push tags, delete branches, or rewrite history.\n"
        "- Use Opus only. Do not switch models.\n"
        "- Run scoped tests and typecheck for the touched package inside this VM.\n"
        f"- Commit all changes to `{branch}` and include this git trailer on the final commit: `{CLOUD_DONE_TRAILER}`\n"
        f"- Push `{branch}` to origin when the implement work is done.\n"
        "\n---\n\n" + str(prompt or "")
    )

def cloud_launch_cmd(prompt, effort="xhigh", environment_id=None):
    """argv for `claude --cloud`. Never uses `-p` (creation rejects that combination). Always `--model opus`.
    claude 2.1.354 treats `--cloud [description]` as consuming the next argv, so `--model` / `--effort` /
    optional `--environment` come first and the prompt sits immediately after `--cloud`."""
    cfg = cloud_cfg()
    env_id = cfg["environment_id"] if environment_id is None else (environment_id or "")
    effort = effort if effort in ("high", "xhigh") else "high"
    cmd = [CLAUDE, "--model", "opus", "--effort", effort]
    if env_id: cmd += ["--environment", env_id]
    cmd += ["--cloud", prompt]
    return cmd

def cloud_followup_cmd(sid, msg):
    """argv for a follow-up into an existing cloud session: `claude -p <msg> --cloud <sid> --output-format json`."""
    return [CLAUDE, "-p", str(msg), "--cloud", str(sid), "--output-format", "json"]

def cloud_launch_env(pool=None, effort="xhigh"):
    """Environment for a cloud launch: pool CLAUDE_CONFIG_DIR isolation and Opus/effort pins. Never Sonnet."""
    pool = pool or current_pool()
    env = dict(os.environ)
    env["ANTHROPIC_MODEL"] = "opus"
    env["CLAUDE_CODE_EFFORT_LEVEL"] = effort if effort in ("high", "xhigh") else "high"
    cdir = (pool or {}).get("config_dir")
    if cdir: env["CLAUDE_CONFIG_DIR"] = cdir
    else: env.pop("CLAUDE_CONFIG_DIR", None)
    # Always drop the inference-only setup-token: on Netcup it overrides ~/.claude/.credentials.json
    # and Claude Cloud environment/session APIs then return HTTP 403. Cloud needs the stored claude.ai login.
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        if cdir: env.pop(k, None)
    return env

def parse_session_id(text):
    m = SESSION_RE.search(str(text or ""))
    return m.group(1) if m else ""

def repo_path(it):
    repo = REPOS.get(it.get("repo") or "") or {}
    return repo.get("path") or ""

def _git_safe_directory(path):
    """git argv prefix that trusts this worktree when the runner user does not own it (bark vs bark-agent)."""
    return ["git", "-c", f"safe.directory={os.path.realpath(path)}", "-C", path]

def remote_branch_sha(path, branch):
    """SHA of origin/<branch> from `git ls-remote origin refs/heads/<branch>`, or ''."""
    if not path or not branch: return ""
    r = sh(_git_safe_directory(path) + ["ls-remote", "origin", f"refs/heads/{branch}"])
    if r.returncode != 0: return ""
    line = (r.stdout or "").strip().splitlines()
    if not line: return ""
    sha = line[0].split()[0]
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else ""

def commit_message(wt, sha):
    r = git(wt, "log", "-1", "--format=%B", sha)
    return r.stdout if r.returncode == 0 else ""

def has_done_trailer(msg):
    return any(ln.strip() == CLOUD_DONE_TRAILER for ln in str(msg or "").splitlines())

def fetch_cloud_branch(wt, branch):
    r = git(wt, "fetch", "-q", "origin", branch)
    if r.returncode != 0: return False
    ff = git(wt, "merge", "-q", "--ff-only", f"origin/{branch}")
    if ff.returncode == 0: return True
    rst = git(wt, "reset", "-q", "--hard", f"origin/{branch}")
    return rst.returncode == 0

def push_seed_branch(wt, branch):
    r = sh(_git_safe_directory(wt) + ["push", "-u", "origin", branch])
    if r.returncode != 0:
        tail = ((r.stderr or "") + ("\n" if (r.stderr or "").strip() and (r.stdout or "").strip() else "") + (r.stdout or "")).strip()
        log(f"cloud seed push {branch} failed: {(tail or f'exit {r.returncode}')[-300:]}")
        return False
    return True

def cloud_scope_ok(it, wt, base):
    """Changed files vs origin/<base> must sit in the item's declared areas. Fail closed when the diff cannot be read."""
    r = git(wt, "diff", "--name-only", f"origin/{base}...HEAD")
    if r.returncode != 0: return False, "could not diff cloud branch against origin/" + str(base)
    areas = _areas(it)
    extra = [p for p in (r.stdout or "").splitlines() if p.strip() and not any(file_in_area(p.strip(), a) for a in areas)]
    if extra: return False, "out-of-scope files: " + ", ".join(extra[:12])
    return True, ""

def send_cloud_followup(sid, msg, pool=None, wt=None):
    """Best-effort follow-up into an existing cloud session. Returns True when the CLI exits 0."""
    if not sid: return False
    cmd = cloud_followup_cmd(sid, msg)
    env = cloud_launch_env(pool or current_pool())
    try:
        r = subprocess.run(cmd, cwd=wt or None, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception as e:
        log(f"cloud follow-up failed: {type(e).__name__}: {str(e)[:120]}")
        return False

def cancel_cloud_session(sid, pool=None, wt=None):
    """Best-effort cancel of a remote Claude Cloud session before local fallback, so pool1 is not billed twice.
    The launch PTY is already reaped when the session id was captured; this asks the CLI to stop the remote VM."""
    if not sid: return False
    ok = send_cloud_followup(sid, STOP_FOLLOWUP, pool=pool, wt=wt)
    log(f"cloud session {sid}: cancel {'accepted' if ok else 'best-effort failed'}")
    return ok

def _close_pty_fd(fd):
    if fd is None: return
    try: os.close(fd)
    except OSError: pass

def _reap_cloud_pty(proc, grace=2.0):
    """Terminate and reap a PTY child (and its session) so a timeout cannot leak the process."""
    if proc is None: return None
    if proc.poll() is None:
        try: os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            try: proc.terminate()
            except OSError: pass
        try: proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                try: proc.kill()
                except OSError: pass
            try: proc.wait(timeout=grace)
            except Exception: pass
    else:
        try: proc.wait(timeout=grace)
        except Exception: pass
    return proc.returncode

def _read_pty_chunk(master_fd):
    """Read one master-fd chunk. Linux raises OSError EIO when the slave closes; treat that as EOF (b'')."""
    try:
        return os.read(master_fd, 8192)
    except OSError as e:
        if getattr(e, "errno", None) in (errno.EIO, errno.EBADF): return b""
        raise

def run_cloud_pty(cmd, cwd=None, env=None, timeout=120):
    """Run argv on a POSIX pseudo-terminal. Returns (returncode, combined_text).
    claude 2.1.354 rejects `--cloud` unless stdin/stdout/stderr are a TTY. Combined PTY output keeps
    session-id and claude.ai/code URL parsing identical to the old piped capture. Raises
    subprocess.TimeoutExpired after killing and reaping the child. Master/slave fds close in finally."""
    if os.name != "posix": raise OSError("claude --cloud PTY launch requires POSIX")
    master_fd = slave_fd = None
    proc = None
    chunks = []
    try:
        master_fd, slave_fd = pty.openpty()
        proc = subprocess.Popen(
            list(cmd), cwd=cwd or None, env=env,
            stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
            start_new_session=True, close_fds=True,
        )
        _close_pty_fd(slave_fd); slave_fd = None
        deadline = None if timeout is None else (time.monotonic() + float(timeout))
        while True:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _reap_cloud_pty(proc)
                    out = b"".join(chunks).decode("utf-8", "replace")
                    raise subprocess.TimeoutExpired(cmd, timeout, output=out)
                wait = min(remaining, 0.25)
            else:
                wait = 0.25
            try:
                ready, _, _ = select.select([master_fd], [], [], wait)
            except (InterruptedError, OSError):
                ready = []
            if master_fd in ready:
                data = _read_pty_chunk(master_fd)
                if not data: break
                chunks.append(data)
                continue
            if proc.poll() is not None:
                # Child exited; drain anything still buffered, then stop on EOF/EIO.
                try: ready, _, _ = select.select([master_fd], [], [], 0)
                except OSError: break
                if master_fd not in ready: break
        rc = proc.poll()
        if rc is None:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            try:
                rc = proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                _reap_cloud_pty(proc)
                out = b"".join(chunks).decode("utf-8", "replace")
                raise subprocess.TimeoutExpired(cmd, timeout, output=out)
        else:
            proc.wait()
        while True:
            try: ready, _, _ = select.select([master_fd], [], [], 0)
            except OSError: break
            if master_fd not in ready: break
            data = _read_pty_chunk(master_fd)
            if not data: break
            chunks.append(data)
        return rc, b"".join(chunks).decode("utf-8", "replace")
    except Exception:
        if proc is not None and proc.poll() is None: _reap_cloud_pty(proc)
        raise
    finally:
        _close_pty_fd(slave_fd)
        _close_pty_fd(master_fd)

def launch_cloud_session(it, wt, prompt, effort, pool=None):
    """Start `claude --cloud` from the worktree on a PTY. Returns (session_id, output). Empty session_id on failure."""
    cmd = cloud_launch_cmd(prompt, effort=effort)
    env = cloud_launch_env(pool or current_pool(), effort=effort)
    try:
        rc, out = run_cloud_pty(cmd, cwd=wt, env=env, timeout=120)
    except Exception as e:
        return "", f"{type(e).__name__}: {e}"
    out = str(out or "").strip()
    sid = parse_session_id(out)
    if rc != 0 and not sid: return "", out or f"claude --cloud exited {rc}"
    return sid, out

def poll_cloud_completion(it, wt, branch, seed_sha, timeout_s=None, clock=None, sleeper=None):
    """Poll origin until the done trailer appears, quiescence elapses after a new SHA, or the lease expires.
    Returns ('done', sha) | ('timeout', last_sha) | ('error', reason)."""
    cfg = cloud_cfg()
    clock = clock or time.time
    sleeper = sleeper or time.sleep
    timeout_s = cfg["timeout_min"] * 60 if timeout_s is None else timeout_s
    path = repo_path(it) or wt
    deadline = clock() + max(0, timeout_s)
    last_sha, last_change = seed_sha, clock()
    saw_new = False
    while True:
        sha = remote_branch_sha(path, branch)
        now = clock()
        if sha and sha != seed_sha:
            if sha != last_sha:
                last_sha, last_change, saw_new = sha, now, True
                git(wt, "fetch", "-q", "origin", branch)
                msg = commit_message(wt, sha) or commit_message(wt, f"origin/{branch}")
                if has_done_trailer(msg): return "done", sha
            elif saw_new and cfg["quiesce_seconds"] >= 0 and (now - last_change) >= cfg["quiesce_seconds"]:
                git(wt, "fetch", "-q", "origin", branch)
                return "done", sha
        if now >= deadline: return "timeout", last_sha
        sleeper(cfg["poll_seconds"])

def run_cloud_implement(it, wt, base, branch, prompt, runner=None):
    """Push the seed branch, launch Claude Cloud implement, poll for completion, fast-forward the local worktree.
    Returns ('done', text) | ('fallback', reason) | ('failed', reason)."""
    id = it["id"]; runner = runner or item_runner(it) or {}
    cfg = cloud_cfg()
    model, effort = cloud_effort(it, runner)
    if model != "opus":
        return "failed", "cloud launch refused: model is not opus"
    wrapped = wrap_cloud_prompt(it, branch, prompt)
    sset(id, "phase", f"implement (cloud, opus {effort})")
    if DRY:
        sset(id, "cloud-session-id", "session_dry")
        return "done", "dry-run cloud implement"
    if not push_seed_branch(wt, branch):
        why = "seed branch push failed"
        return ("fallback", why) if cfg["fallback_to_local_on_timeout"] else ("failed", why)
    seed = remote_branch_sha(repo_path(it) or wt, branch) or (git(wt, "rev-parse", "HEAD").stdout or "").strip()
    sset(id, "cloud-seed-sha", seed)
    pool = item_pool(id)
    sid, out = launch_cloud_session(it, wt, wrapped, effort, pool=pool)
    if sid: sset(id, "cloud-session-id", sid)
    if not sid:
        why = "cloud launch did not return a session id: " + scrub(out)[:160]
        log(f"{id}: {why}")
        return ("fallback", why) if cfg["fallback_to_local_on_timeout"] else ("failed", why)
    log(f"{id}: Claude Cloud session {sid} (opus {effort})")
    status, sha = poll_cloud_completion(it, wt, branch, seed)
    if status != "done":
        cancel_cloud_session(sid, pool=pool, wt=wt)
        sset(id, "cloud-fallback", status)
        why = f"cloud implement {status} after {cfg['timeout_min']} min"
        log(f"{id}: {why}; falling back to local Netcup implement" if cfg["fallback_to_local_on_timeout"] else f"{id}: {why}")
        if cfg["fallback_to_local_on_timeout"]:
            mark_local(id)
            return "fallback", why
        return "failed", why
    if not fetch_cloud_branch(wt, branch):
        why = "could not fast-forward the local worktree to origin/" + branch
        return ("fallback", why) if cfg["fallback_to_local_on_timeout"] else ("failed", why)
    ok, why = cloud_scope_ok(it, wt, base)
    if not ok:
        if sid: send_cloud_followup(sid, "Revert out-of-scope files and push again. " + why, pool=pool, wt=wt)
        return "failed", why
    sset(id, "cloud-done-sha", sha or "")
    return "done", f"cloud implement completed at {(sha or '')[:12]}"

def cloud_used(running):
    return sum(1 for i in (running or {}) if cloud_item(i))

def cloud_status_counts(running=None):
    cfg = cloud_cfg()
    used = cloud_used(running or {})
    return used, cfg["max_slots"], cfg["enabled"]
