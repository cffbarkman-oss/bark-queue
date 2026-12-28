"""bqlib/agents.py: building and running implement, review, fix and research agent calls: prompts, worktrees, permissions, costs, the trunk baseline.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import zlib, os, json, re, time, subprocess, threading, fnmatch, shutil, datetime, uuid, glob, stat, shlex, tempfile, hashlib
from bqlib.common import COLS, DRY, ETHERSCAN_ENV, HOME, LOGS, P, PROMPTS, QUEUE_TSV, REVIEWS, TERMINAL, _IS_RUNNER, now_s
from bqlib.settings import (REPOS, SECRET_NOTE, SETTINGS, boost_effort, capped_effort, claude_pools, current_pool, first_pool, log, multi_pool,
    plain_under_home, pool_note, pool_rescope, pool_scope, relhome, scrub, ss_redact)
from bqlib.state import (LOCK, fix_rounds_used, item_pool, parse_reset, path_inside, pause_until, report_dir, report_path, report_written, sdel, sdir, secret_sweep,
    set_pause, sget, sset, status)
from bqlib.tsv import (GATE11_SUBJECT_RE, bloom_imported, declared_areas, fragment_id, item_fragments, item_implicit_areas, kind_of, parse_tsv,
    queue_row, scope_areas, sync_md, write_rows)
from bqlib.github import (AGENT_ROOT, AGENT_USER, CODEX_HOME_AGENT, AgentTokenRefused, agent_git_cmd, agent_repo_path, agent_tmpdir, ci_withdraw_before_push, git,
    in_agent_root, is_dirty, kill_group, latest_worktree_mtime, merge_main_hold, open_prs, post_agent_text, SandboxRefused, sandbox_cmd, sandbox_required, sh, stop_unit, token_cfg)
from bqlib.build_cache import BC_INSTALL, BC_RO_RE, BcPlan, bc_cfg, bc_plan, git_raw
from bqlib.overlap import base_of, file_in_area, is_glob, lit, live_running, overlap_blocks
from bqlib.models import (
    c5_opus_shadow_record,agent_track, bundle_push, codex_failure, codex_login_clear, codex_login_mark, codex_reset_after, CODEX_AUTH_RE, fable_only,
    fable_pace_mode, fable_reserve_item, fable_seat_counts, fable_standin, gate_b_rereview, impl_pool_of, is_limit_error, is_overload, item_runner, money_item, oc_model_arg,
    open_pr, p4_money_areas, provider_of, record_route, resolve_model, review_order, reviewers_for, run_effort, setstatus, sync_merge_label,
    wait_pause, later_gates_leftovers, DrainRestart)
from bqlib.claude_cloud import cloud_item, run_cloud_implement

def agent_mode_for(it):
    """New items only: never an adopted worktree, only Claude- and codex-runner items, only those the rollout settings name.
    queue-65: a codex item needs no rollout entry: codex runs only as bark-agent, whose home holds its login."""
    cfg = SETTINGS.get("agent_user", {})
    if DRY or not cfg.get("enabled") or it.get("adopt") not in ("-", "", None): return False
    runner = (item_runner(it) or {}).get("runner")
    if runner not in ("claude", "codex"): return False
    if any(fnmatch.fnmatch(it["id"], g) for g in cfg.get("exclude", [])): return False
    if cfg.get("exclude_areas_re") and not cfg.get("programs_enabled") and re.search(cfg["exclude_areas_re"], it.get("areas", "")): return False
    if runner == "codex": return True
    return kind_of(it) in cfg.get("kinds", []) or any(fnmatch.fnmatch(it["id"], g) for g in cfg.get("items", []))

# ---------- agent invocation ----------
CLAUDE = os.path.expanduser("~/.local/bin/claude")
OPENCODE = os.path.expanduser("~/.opencode/bin/opencode")
CODEX = "/home/bark/.npm-global/bin/codex"   # queue-65: bark's npm install, read-only in every agent unit (SANDBOX_RO_DEFAULT); runs as bark-agent
TMUX = ["tmux", "-L", "bqueue"]   # own tmux server, so systemd-run --scope really holds it (rev-bq-03 bq3-007)
DENY_COMMON = ["Bash(gh pr merge:*)", "Bash(gh pr create:*)", "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh pr ready:*)", "Bash(gh pr close:*)",
               "Bash(gh pr review:*)", "Bash(gh pr reopen:*)", "Bash(gh api -X:*)", "Bash(gh api --method:*)", "Bash(gh repo:*)", "Bash(gh release:*)", "Bash(gh workflow run:*)", "Bash(gh run rerun:*)", "Bash(gh secret:*)",
               "Bash(git push:*)", "Bash(git reset --hard:*)", "WebFetch", "WebSearch"]
# ---------- agent guardrails (queue-08, owner Q2 8 Dec 2026; research-12 F11) ----------
# Denied for every role, on top of DENY_COMMON: gh api, gh auth, dumps of the environment, and reads of the credential folders
# and of *.env files, through the file tools (Read covers Read, Grep and Glob) and through the usual shell readers.
# These rules stop an agent that reaches for a secret by habit; they are not a sandbox (the bark-agent sandbox, B1, is).
CONTEXT_PACK = "/home/bark/bark-context"
SECRET_DIRS = (".config/bark", ".config/" + AGENT_USER, ".ssh", ".config/gh")   # bark's env files, the agent's own token files (B1), ssh keys, gh's token store
SECRET_HOMES = ("~", "//home/bark", "//home/" + AGENT_USER)
ENV_FILE_READERS = ("cat", "head", "tail", "less", "more", "nl", "tac", "strings", "xxd", "od", "hexdump", "base64", "source", ".", "cp")
DENY_SECRETS = (["Bash(gh api:*)", "Bash(gh auth:*)", "Bash(env)", "Bash(env:*)", "Bash(printenv)", "Bash(printenv:*)",
                 "Bash(export -p:*)", "Bash(declare -x:*)", "Bash(declare -p:*)", "Bash(set)", "Bash(*/proc/*/environ*)"]
                + [f"Read({h}/{d}/**)" for d in SECRET_DIRS for h in SECRET_HOMES] + ["Read(**/*.env)", "Read(//**/*.env)"]
                + ["Bash(*.config/bark*)", "Bash(*.config/gh*)", "Bash(*/.ssh*)", "Bash(* .ssh*)"]
                + [f"Bash({c} *.env)" for c in ENV_FILE_READERS] + [f"Bash({c} *.env *)" for c in ENV_FILE_READERS])
# The same commands in the forms that get past a rule on the first word (research-12 F11 named `/usr/bin/gh` and `command -p`;
# review round 1): with a path in front, behind `command`, `exec` or `eval`, or handed to a shell (`bash -c`, `/bin/sh -lc`:
# any word ending in `sh` before it). `env` only as the command itself (the word is in too many honest commands to match it
# anywhere): path-qualified at the start, behind `command` or `exec`, or first in a shell's -c text. Text patterns, not a
# sandbox: a script, another wrapper or an interpreter still gets past. opencode-permissions.json holds the same forms.
WRAPPED_CMDS = [r[5:-3] for r in DENY_COMMON if r.startswith("Bash(")] + ["gh api", "gh auth"]
def wrapped_forms(c): return [f"*/{c}*", f"command *{c}*", f"exec *{c}*", f"eval *{c}*", f"*sh *{c}*"]
ENV_WRAPPERS, ENV_SHELL_FLAGS = ("command", "command -p", "exec"), ("-c", "-lc")
DENY_WRAPPED = ([f"Bash({f})" for c in WRAPPED_CMDS for f in wrapped_forms(c)]
                + ["Bash(/*/env)", "Bash(/*/env *)"]
                + [f"Bash({w} {t}{tail})" for w in ENV_WRAPPERS for t in ("env", "/*/env") for tail in ("", " *")]
                + [f"Bash(*sh {fl} {q}{t}*)" for fl in ENV_SHELL_FLAGS for q in ("", "'", '"') for t in ("env", "/*/env")]
                + ["Bash(*printenv*)", "Bash(export)"])
# queue-65: the codex login (CODEX_HOME_AGENT/auth.json) is in the agent home, which every bqa unit binds read-write, and bark's own
# ~/.codex may hold another. No Claude or OpenCode agent may read either folder: the file tools and the usual shell forms are denied,
# the same pattern as a second Claude pool's .credentials.json (queue-60), for the whole folder (codex keeps its logs and state there
# too). Always on: the rules cost nothing when no codex login exists. Text patterns, not a sandbox, as everything above.
DENY_CODEX = ["Read(~/.codex/**)", f"Read(/{CODEX_HOME_AGENT}/**)", "Bash(*.codex*)", "Bash(*CODEX_HOME*)"]
OPENCODE_CODEX_DENY = [("read", "*/.codex/*"), ("external_directory", "*/.codex/*"), ("shell", "*.codex*"), ("shell", "*CODEX_HOME*")]
def rule_path(p):
    """An absolute path in the form Claude permission rules use (`//abs`). Only plain path characters are accepted, so a path
    can never widen a rule or end it early; anything else stops the agent call (fail closed)."""
    p = os.path.abspath(str(p))
    if not re.fullmatch(r"/[A-Za-z0-9._/+@=-]*", p): raise RuntimeError("path not usable in a permission rule: " + p[:80])
    return "/" + p
def claude_perms(role, id, wt, report=None):
    """(allowedTools, disallowedTools, --add-dir folders) for one Claude agent call (queue-08, requirements 1 and 2).
    - Added folders: code roles get the context pack only; research gets only the folder of its report. Never the queue home.
    - Claude Code has no read-only --add-dir, and acceptEdits accepts edits in every added folder, so `Edit(<pack>/**)` is
      denied for every role (an Edit rule covers Edit, Write and NotebookEdit). Code roles are also denied edits in the queue home.
    - Edit and Write are no longer allowed by name. A bare allow lets the Write tool create files anywhere the user may write
      (checked 10 Dec 2026: a file outside the worktree and every added folder was written). Edits are allowed by scoped
      rules instead: the item's temp folder, the worktree for implement and fix, the report folder for research (acceptEdits
      accepts edits in the worktree and the added folders as well). Every other path needs a prompt, which a `-p` run refuses.
    - settings claude_guardrails = false gives the flags from before queue-08 (rollback switch, HOWTO)."""
    if not SETTINGS.get("claude_guardrails", True):
        return (["Read", "Grep", "Glob", "Bash"] + ([] if role == "review" else ["Edit", "Write"]),
                list(DENY_COMMON) + (["Edit", "Write"] if role == "review" else []), [HOME, CONTEXT_PACK])
    allow = ["Read", "Grep", "Glob", "Bash"]
    deny = list(DENY_COMMON) + list(DENY_SECRETS) + list(DENY_WRAPPED) + list(DENY_CODEX) + [f"Edit({rule_path(CONTEXT_PACK)}/**)"]
    # queue-60: agents can reach a second pool's folder, so its login file is denied (multi-pool only).
    if multi_pool(): deny += [f"Read({rule_path(p['config_dir'])}/.credentials.json)" for p in claude_pools()[1:]] + ["Bash(*.credentials.json*)"]
    if role == "review": deny += ["Edit", "Write", "NotebookEdit"]
    else: allow.append(f"Edit({rule_path('/tmp' if in_agent_root(wt) else item_tmpdir(id))}/**)")   # sandboxed agents have a private /tmp
    if role == "research":
        rdir = os.path.dirname(report) if report else report_dir()
        return allow + [f"Edit({rule_path(rdir)}/**)"], deny, [rdir]
    if role != "review":
        try: allow.append(f"Edit({rule_path(wt)}/**)")
        except RuntimeError: pass   # a worktree path no rule can name gets no allow rule (the safe side); acceptEdits still covers it
    if not path_inside(wt, HOME): deny.append(f"Edit({rule_path(HOME)}/**)")   # a dry-run worktree lives inside the scratch home
    return allow, deny, [CONTEXT_PACK]
def codex_cmd(id, role, eff, wt, p, report=None):
    """queue-65: the argv of one Astra call, the owner's verified contract (codex-cli 0.179.0, netcup, 19 Dec):
    `codex exec -m <model> -c model_reasoning_effort=<effort> --skip-git-repo-check --json -s workspace-write -C <wt> <prompt>`,
    with stdin closed (github.py CODEX_STDIN_CLOSED, and the caller's /dev/null). Standard 1x speed only: no Fast or Ultrafast
    flag is ever passed, and --ignore-user-config keeps a config.toml in the login folder from adding one (or another model,
    provider or effort). The effort is capped at high (settings.capped_effort). --ephemeral: codex keeps no session files in the
    agent home (no codex phase is ever resumed). `--` ends the options, so no prompt is ever read as a flag or a subcommand.
    --add-dir names the one folder outside the worktree a role must write: the agent clone's .git for implement and fix (a commit
    in a git worktree writes there), the report's folder for research; a reviewer gets none, so it can never commit."""
    effort = capped_effort(eff.get("effort"), eff.get("model"), "codex")
    sandbox = "danger-full-access" if in_agent_root(wt) else "workspace-write"
    cmd = [CODEX, "exec", "-m", str(eff["model"]), "-c", f"model_reasoning_effort={effort}", "-c", "approval_policy=never", "--skip-git-repo-check", "--json",
           "-s", sandbox, "-C", wt, "--ephemeral", "--ignore-user-config"]
    if role == "research": extra = os.path.dirname(report) if report else report_dir()
    elif role in ("implement", "fix") and in_agent_root(wt):
        repo = (queue_row(id) or {}).get("repo")
        extra = os.path.join(agent_repo_path(repo), ".git") if repo in REPOS else None
    else: extra = None
    if extra: cmd += ["--add-dir", extra]
    return cmd + ["--", p]
def agent_cmd(id, role, runner, eff, wt, p, sid, resuming, report=None):
    """(argv, extra environment) of one agent call. Real runs start it; dry runs record it in state/<id>/dry-cmd-<tag>.json."""
    if runner["runner"] == "codex": return codex_cmd(id, role, eff, wt, p, report), None
    if runner["runner"] == "claude":
        allow, deny, dirs = claude_perms(role, id, wt, report)
        cmd = [CLAUDE, "-p", RESUME_PROMPT if resuming else p, "--model", eff["model"], "--effort", eff.get("effort", "high"),
               "--permission-mode", "acceptEdits", "--allowedTools"] + allow + ["--disallowedTools"] + deny
        for d in dirs: cmd += ["--add-dir", d]
        # stream-json emits NDJSON while the agent works; --output-format json stays silent until exit and
        # made read-only opus-xhigh reviews look idle. --verbose is required with stream-json.
        return cmd + ["--output-format", "stream-json", "--verbose"] + (["--resume", sid] if resuming else ["--session-id", sid]), None
    # opencode volume runner. The rules are in the configuration install_opencode_config writes; the PATH shim (guard/) stays as
    # a second layer. OpenCode's shared background service does not get the caller's environment, so the shim only reaches the
    # tools of a private server: --standalone (settings opencode_standalone = false turns it off).
    cmd = [OPENCODE, "run"] + (["--standalone"] if SETTINGS.get("opencode_standalone", True) else []) + \
          ["--model", oc_model_arg(runner), "--auto", "--format", "json", "--archived", "--title", f"{id}", p]
    return cmd, {"PATH": P("guard") + ":" + os.environ["PATH"], "BQ_GUARD": "1"}
def gh_guard_missing():
    """guard/gh is a symlink to the root-owned installed v2 allowlist (/usr/local/libexec/bark-guard/gh). If the target is missing,
    PATH lookup skips the dangling link and runs the real gh, so OpenCode's second layer would be gone without a word: "" when it
    resolves to an executable file, else the reason (no OpenCode start then; live-reconcile review round 0)."""
    g = P("guard", "gh")
    if os.path.isfile(g) and os.access(g, os.X_OK): return ""
    return f"{g} does not resolve to an executable file (T3 installs /usr/local/libexec/bark-guard/gh from guard/gh.v2)"
OPENCODE_RULES, OPENCODE_CONFIG = "opencode-permissions.json", "opencode.jsonc"
OPENCODE_MARK = "// Bark queue guardrails (queue-08)"
def opencode_config_text():
    """The OpenCode configuration the runner installs: opencode-permissions.json without its notes, with {BQ_HOME} and
    {BQ_CONTEXT} filled in. Raises when the file is missing, not JSON, or not two non-empty rule lists."""
    raw = open(P(OPENCODE_RULES), encoding="utf-8").read()
    for k, v in (("{BQ_HOME}", HOME), ("{BQ_CONTEXT}", CONTEXT_PACK)): raw = raw.replace(k, rule_path(v)[1:])
    cfg = {k: v for k, v in json.loads(raw).items() if not k.startswith("//")}
    for sec in ("permissions", "policies"):
        rows = cfg.get(sec)
        if not (isinstance(rows, list) and rows and all(isinstance(r, dict) and set(r) == {"action", "resource", "effect"}
                                                         and all(isinstance(x, str) and x for x in r.values()) for r in rows)):
            raise RuntimeError(f"{OPENCODE_RULES}: '{sec}' must be a non-empty list of action/resource/effect rules")
    # queue-65: the codex login denies (DENY_CODEX) go last, where they win over any earlier allow (the last match counts)
    cfg["permissions"] = cfg["permissions"] + [{"action": a, "resource": r, "effect": "deny"} for a, r in OPENCODE_CODEX_DENY]
    cfg["policies"] = cfg["policies"] + [{"action": "tool.use", "resource": f"{a}:{r}", "effect": "deny"} for a, r in OPENCODE_CODEX_DENY]
    return (f"{OPENCODE_MARK}: written by bqueue from {OPENCODE_RULES} before every OpenCode run. Edit that file, not this one.\n"
            + json.dumps(cfg, indent=2) + "\n")
def opencode_config_roots():
    """The folders that may hold the runner's OpenCode configuration: the runner's own worktree folders, so the denies never
    land on a folder with someone's working checkouts. settings opencode_config_dirs adds more (an adopted worktree elsewhere)."""
    return [os.path.abspath(d) for d in ["/home/bark/code/wt", P("dry-wt")] + list(SETTINGS.get("opencode_config_dirs") or [])]
def install_opencode_config(wt):
    """Requirement 3. OpenCode reads opencode.json(c) from the session folder up to the filesystem root, and a policy in an
    outer folder cannot be lifted by a file further in (docs read 10 Dec 2026). So the rules are written one level above the
    item worktree: outside every repository, where no commit, PR or `git clean` reaches them.
    Returns "" when the file is in place, else the reason; the caller then does not start OpenCode (fail closed)."""
    if not SETTINGS.get("opencode_permissions", True): return ""   # rollback switch: the PATH shim alone, as before queue-08
    d = os.path.dirname(os.path.abspath(str(wt)).rstrip("/"))
    if d not in opencode_config_roots(): return f"{d} is not a runner worktree folder (settings opencode_config_dirs)"
    try:
        text = opencode_config_text()
        for other in ("opencode.json", os.path.join(".opencode", "opencode.json"), os.path.join(".opencode", "opencode.jsonc")):
            if os.path.lexists(os.path.join(d, other)): return f"{os.path.join(d, other)} exists and is not the runner's; merge it by hand"
        dest = os.path.join(d, OPENCODE_CONFIG)
        if os.path.lexists(dest):
            if os.path.islink(dest) or not os.path.isfile(dest): return f"{dest} is not a regular file"
            cur = open(dest, encoding="utf-8", errors="replace").read()
            if cur == text: return ""
            if not cur.startswith(OPENCODE_MARK): return f"{dest} was not written by the runner; merge it by hand"
        tmp = f"{dest}.tmp-{os.getpid()}-{threading.get_ident()}"
        with open(tmp, "w", encoding="utf-8") as f: f.write(text)
        os.chmod(tmp, 0o644); os.replace(tmp, dest)
        return ""
    except Exception as e: return f"{type(e).__name__}: {str(e)[:160]}"
def kill_leftover_agents():
    """On runner start: an agent the previous runner left behind (runner killed, crash) must not keep working next to the
    agent that resumes its item. Each agent runs in its own process group and records its pid in state/<id>/agent.pid."""
    if not DRY:
        r = subprocess.run(["systemctl", "list-units", "--plain", "--no-legend", "--all", "bqa-*", "bqv-*", "bqs-*"], capture_output=True, text=True, cwd="/")
        for line in r.stdout.splitlines():
            unit = line.split()[0] if line.split() else ""
            if unit.endswith(".service"):
                log(f"stopping the sandboxed agent left by the previous runner ({unit}); its item resumes"); stop_unit(unit)
        try: vc_sweep_stale()   # queue-51: the bqv-verify-* units are stopped above; their queued/running status is not live
        except Exception as e: log(f"verified cache: stale status sweep failed: {type(e).__name__}: {str(e)[:120]}")
    # queue-18 (rev-bq-04 bq4-009, bq4-011): a later-gates run outside the sandbox is no unit; its recorded group is stopped here,
    # and the folder of any run (a bqv-later-* unit is stopped above) is removed, before this runner can start a new one
    try: later_gates_leftovers()
    except Exception as e: log(f"later gates: leftover sweep failed: {type(e).__name__}: {str(e)[:120]}")
    for f in glob.glob(P("state", "*", "agent.pid")):
        try:
            pid = int(open(f).read().strip())
            cmdline = open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
            if ("claude" in cmdline or "opencode" in cmdline) and os.getpgid(pid) == pid:
                log(f"{os.path.basename(os.path.dirname(f))}: stopping the agent left by the previous runner (pid {pid}); its session is resumed")
                kill_group(pid)
        except Exception: pass
        try: os.remove(f)
        except Exception: pass
def item_tmpdir(id): return f"/tmp/bq-{id}"
ETHERSCAN_NOTE = ("\n\nEtherscan (owner pick B3, 9 Dec): `ETHERSCAN_API_KEY` is set in your environment. Use it only read-only with the Etherscan "
                  "API v2 (`https://api.etherscan.io/v2/api?chainid=<id>&...&apikey=$ETHERSCAN_API_KEY`). On the free plan BNB Chain (56) and Base "
                  "(8453) answer only the contract source-code/ABI calls; other calls there return 'Free API access is not supported for this chain': "
                  "use free RPC or explorer sources instead, never a paid plan. Stay under 3 calls per second. Never print, log, commit or "
                  "quote the key or a URL that contains it (write `apikey=<redacted>` in reports).")
def etherscan_item(id):
    return bool(id) and os.path.exists(ETHERSCAN_ENV) and any(fnmatch.fnmatch(id, g) for g in SETTINGS.get("etherscan_items", []))
CPU_KEEP_S = 1800   # an id asked again within this time gets the same window (a check's steps, the inputs a check records)
_cpu_lock = threading.Lock()
_cpu_picks = {}   # id -> (window, when last asked): starts of the last minute are not in systemd's list yet
def unit_cpu_windows():
    """cw-check-cpu-placement: {unit id without its prefix: set of CPUs} of the running bqa-/bqs-/bqv- units that are pinned, from systemd
    (one read-only call, about 10 ms). None when that is not known; the caller then places by hash as before."""
    if DRY: return None
    try:
        r = subprocess.run(["systemctl", "show", "bqa-*", "bqs-*", "bqv-*", "-p", "Id,ActiveState,CPUAffinity"], capture_output=True, text=True, timeout=5)
        if r.returncode != 0: return None
        out = {}
        for block in r.stdout.split("\n\n"):
            d = dict(ln.split("=", 1) for ln in block.splitlines() if "=" in ln)
            if d.get("ActiveState") not in ("active", "activating") or not d.get("CPUAffinity"): continue
            cpus = set()
            for part in re.split(r"[ ,]+", d["CPUAffinity"].strip()):
                a, _, b = part.partition("-"); cpus.update(range(int(a), int(b or a) + 1))
            uid = d.get("Id", "").split("-", 1)[-1].removesuffix(".service")
            out[uid] = out.get(uid, set()) | cpus
        return out
    except Exception: return None
def least_used_window(start, k, n, windows):
    """First CPU of the k-CPU window (wrapping round n) that the fewest units share: smallest maximum per CPU, then smallest sum. Ties: a
    start that is a multiple of k (leaves no single free CPUs), then the next one from `start` upwards, so the answer is deterministic."""
    use = [0] * n
    for w in windows:
        for c in w:
            if 0 <= c < n: use[c] += 1
    def cost(s):
        u = [use[(s + i) % n] for i in range(k)]
        return max(u), sum(u), s % k != 0, (s - start) % n
    return min(range(n), key=cost)
def agent_cpus(id):
    """CPU list for one agent lane (settings agent_cpus = how many CPUs, 0 = no limit). node --test and other tools size their
    worker pools from the affinity, so one lane's test burst no longer starts a process per CPU (audit 9 Dec: 15 per lane).
    cw-check-cpu-placement: the window is the one the fewest running units share. Before, it came from crc32(id) alone, so units piled up
    on some CPUs while others had none. An unknown occupancy falls back to that hash. The number of CPUs is unchanged."""
    k = int(SETTINGS.get("agent_cpus", 0) or 0); n = os.cpu_count() or 1
    if not id or k <= 0 or k >= n: return None
    start = zlib.crc32(id.encode()) % n   # any of the n CPUs: lanes spread over the whole machine (was 4 windows)
    with _cpu_lock:   # one pick at a time, so two threads that start units together see each other
        now = time.time(); running = unit_cpu_windows()
        for x in [x for x, (_, t) in _cpu_picks.items() if now - t > CPU_KEEP_S and x not in (running or {})]: del _cpu_picks[x]
        w = _cpu_picks.get(id, (None, 0))[0]
        if w is None or len(w) != k:
            if running is not None:
                used = {x: set(p) for x, (p, t) in _cpu_picks.items() if now - t < 60}
                used.update(running); used.pop(id, None)
                start = least_used_window(start, k, n, used.values())
            w = [(start + i) % n for i in range(k)]
        if running is not None: _cpu_picks[id] = (w, now)
    return ",".join(map(str, w))
_swept = [0.0]
def sweep_tmp(items, now=None):
    """Owner pick D6 (9 Dec): /tmp is RAM-backed. Once an hour, remove an item's leftover temp folders (its /tmp/bq-<id> and the
    agent's Claude scratch /tmp/claude-<uid>/-home-bark-code-wt-bq-<id>) once the item finished and nothing in them changed for
    24 h. Running or unfinished items are never touched. Returns the removed paths."""
    now = now or time.time()
    if now - _swept[0] < 3600: return []
    _swept[0] = now
    known = {it["id"] for it in items}; gone = []
    cands = [(d, os.path.basename(d.rstrip("/"))[3:]) for d in glob.glob("/tmp/bq-*/")]
    cands += [(d, d.rstrip("/").split("-home-bark-code-wt-bq-", 1)[1]) for d in glob.glob(f"/tmp/claude-{os.getuid()}/-home-bark-code-wt-bq-*/")]
    for d, id in cands:
        if id not in known or status(id) not in TERMINAL: continue
        try:
            newest = max([os.path.getmtime(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs] + [os.path.getmtime(d)])
        except Exception: continue
        if now - newest < 86400: continue
        shutil.rmtree(d, ignore_errors=True); gone.append(d)
    if gone: log(f"tmp sweep: removed {len(gone)} leftover temp folder(s) of finished items: {', '.join(os.path.basename(g.rstrip('/')) for g in gone)[:300]}")
    return gone
def feed_stdin(p, text):
    """Write `text` to the child's stdin and close it (a short line fits the pipe buffer, so this never blocks on the child)."""
    if not text or not p.stdin: return
    try: p.stdin.write(text.encode()); p.stdin.close()
    except Exception: pass
def _file_mtime(path):
    try: return os.path.getmtime(path) if path else 0.0
    except OSError: return 0.0
def agent_progress_mtime(json_out, err_file, wt):
    """max(mtime(json_out), mtime(err_file), latest worktree mtime). Missing paths count as 0."""
    return max(_file_mtime(json_out), _file_mtime(err_file), latest_worktree_mtime(wt))
_CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
CPU_PROGRESS_NSEC = 50_000_000   # 50 ms: ignore scheduler noise from a sleeping wedged process
def claude_config_dir():
    """Host path of the active Claude config dir (pool config_dir, else CLAUDE_CONFIG_DIR, else ~/.claude)."""
    cdir = (current_pool() or {}).get("config_dir")
    if cdir: return cdir
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
def pool_config_dir_off_limits():
    """True when the active pool's config_dir lives in the agent home. The runner must not open, list or stat it."""
    return bool((current_pool() or {}).get("config_dir"))
def item_claude_sids(id=None, sid=None):
    """Session ids whose transcripts count as progress for this run."""
    out = []
    if sid: out.append(str(sid))
    if id:
        try:
            for fn in os.listdir(P("state", id)):
                if not fn.startswith("session-"): continue
                try: v = open(P("state", id, fn), encoding="utf-8").read().strip()
                except Exception: continue
                if v and v not in out: out.append(v)
        except Exception:
            pass
    return out
def claude_transcript_mtime(config_dir=None, sid=None, sids=None):
    """Newest mtime of Claude session transcripts under <config>/projects/. 0 when none exist.
    When sid/sids are given, only those session files count, so another agent's writes cannot keep a wedged run alive."""
    want = [str(s) for s in (sids or []) if s]
    if sid: want.append(str(sid))
    if not config_dir and pool_config_dir_off_limits():
        return 0.0   # second-pool transcripts stay in the agent home; CPU and stream-json still count as progress
    root = os.path.join(config_dir or claude_config_dir(), "projects")
    newest = 0.0
    if not os.path.isdir(root): return 0.0
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                if not fn.endswith(".jsonl"): continue
                if want and not any(s in fn for s in want): continue
                newest = max(newest, _file_mtime(os.path.join(dirpath, fn)))
    except OSError:
        return newest
    return newest
def _pid_cpu_nsec(pid):
    try:
        stat = open(f"/proc/{int(pid)}/stat", "rb").read().decode("utf-8", "replace")
        fields = stat.rsplit(")", 1)[-1].split()
        ticks = int(fields[11]) + int(fields[12])   # utime + stime
        return int(ticks * 1_000_000_000 / max(1, _CLK_TCK))
    except Exception:
        return 0
def agent_cpu_nsec(p, id=None, sandboxed=False):
    """CPU time of the agent run in nanoseconds: systemd CPUUsageNSec for a sandbox unit, else the process group."""
    if sandboxed and id:
        try:
            r = subprocess.run(["sudo", "-n", "systemctl", "show", f"bqa-{id}.service", "-p", "CPUUsageNSec", "--value"],
                               capture_output=True, text=True, timeout=5)
            v = (r.stdout or "").strip()
            if r.returncode == 0 and v.isdigit(): return int(v)
        except Exception:
            pass
    pgid = getattr(p, "pid", None)
    if not pgid: return 0
    total = 0
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit(): continue
            try:
                st = open(f"/proc/{name}/stat", "rb").read().decode("utf-8", "replace")
                fields = st.rsplit(")", 1)[-1].split()
                if len(fields) > 12 and fields[2] == str(pgid):
                    total += _pid_cpu_nsec(int(name))
            except Exception:
                continue
    except Exception:
        return _pid_cpu_nsec(pgid)
    return total or _pid_cpu_nsec(pgid)
def _agent_poll_s(poll_s=None):
    if poll_s is not None:
        try: return max(0.05, float(poll_s))
        except Exception: pass
    try: return max(0.05, float(SETTINGS.get("agent_poll_seconds", 15)))
    except Exception: return 15.0
def _agent_inactivity_s(inactivity_min=None):
    raw = SETTINGS.get("agent_inactivity_min", 20) if inactivity_min is None else inactivity_min
    try:
        m = float(raw)
        return m * 60 if m > 0 else 0.0
    except Exception:
        return 20.0 * 60
def _stop_agent_run(p, id, sandboxed):
    if id:
        try: stop_unit(f"bqa-{id}")
        except Exception: pass
    try: kill_group(p.pid)
    except Exception: pass
    try: p.wait(timeout=60)
    except Exception: pass
def wait_agent_process(p, json_out, wt, id=None, sandboxed=False, poll_s=None, inactivity_min=None, sid=None, watch_transcripts=False):
    """Wait for an agent with a wall-clock ceiling (agent_timeout_min) and an inactivity guard (agent_inactivity_min).
    Progress is stdout/stderr, worktree writes, Claude transcript writes, or CPU growth. rc 124 on either timeout.
    The hard agent_timeout_min ceiling is unchanged."""
    err_file = (json_out[:-5] + ".err") if json_out and str(json_out).endswith(".json") else (str(json_out) + ".err" if json_out else None)
    poll = _agent_poll_s(poll_s)
    try: wall = float(SETTINGS.get("agent_timeout_min", 300)) * 60
    except Exception: wall = 300.0 * 60
    idle = _agent_inactivity_s(inactivity_min)
    started = time.time()
    last_io = max(_file_mtime(json_out), _file_mtime(err_file), started)
    last_prog = last_io
    last_cpu = agent_cpu_nsec(p, id=id, sandboxed=sandboxed)
    tx_sids = item_claude_sids(id, sid) if (watch_transcripts or sid) else []
    watch_tx = bool(watch_transcripts or sid or tx_sids)
    last_tx = claude_transcript_mtime(sids=tx_sids or None) if watch_tx else 0.0
    scan_after = min(60.0, idle / 2) if idle else 60.0
    while True:
        left = wall - (time.time() - started)
        if left <= 0:
            log(f"{id or '?'}: agent wall-clock timeout after {SETTINGS.get('agent_timeout_min', 300)} min; stopping")
            _stop_agent_run(p, id, sandboxed); return 124
        try:
            return p.wait(timeout=min(poll, max(0.05, left)))
        except subprocess.TimeoutExpired:
            io_now = max(_file_mtime(json_out), _file_mtime(err_file))
            if io_now > last_io:
                last_io = io_now; last_prog = max(last_prog, io_now)
            elif time.time() - last_io >= scan_after:
                wt_now = latest_worktree_mtime(wt)
                if wt_now > last_prog: last_prog = wt_now
            cpu_now = agent_cpu_nsec(p, id=id, sandboxed=sandboxed)
            if cpu_now >= last_cpu + CPU_PROGRESS_NSEC:
                last_cpu = cpu_now; last_prog = time.time()
            if watch_tx:
                tx_now = claude_transcript_mtime(sids=tx_sids or None)
                if tx_now > last_tx:
                    last_tx = tx_now; last_prog = max(last_prog, tx_now)
            if idle and time.time() - last_prog >= idle:
                log(f"{id or '?'}: agent inactivity kill after {idle / 60:g} min with no stdout, stderr, worktree writes, transcript writes or CPU progress; rc 124")
                _stop_agent_run(p, id, sandboxed); return 124
        except Exception:
            # FakePopen.wait in tests returns immediately and never raises TimeoutExpired
            try: return p.wait(timeout=0)
            except Exception: return getattr(p, "returncode", 1) or 0
def run_cmd(cmd, wt, json_out, env_extra=None, use_token=False, id=None, stdin_text=None, codex=False, poll_s=None, inactivity_min=None, sid=None):
    """stdin_text (queue-21): one line written to the agent's stdin, then closed (the effort-grant nonce the claude wrapper reads).
    codex (queue-65): a codex call. It runs only in the bark-agent sandbox, as a codex unit (sandbox_cmd codex_home), with
    stdin /dev/null; anywhere else it does not start (fail closed): as bark it would find no login, or bark's own."""
    if codex:
        if stdin_text is not None or use_token: raise ValueError("a codex call takes no stdin text and no Claude token")
        if not (id and in_agent_root(wt)):
            return refuse_call(id, json_out, f"codex runs only in the bark-agent sandbox (its login is in {CODEX_HOME_AGENT}); "
                                             f"the worktree {wt} is outside it, so no codex session started (queue-65)")
    # queue-60: a Claude call is one with use_token.
    # On a second pool it runs only in the bark-agent sandbox.
    # There the pool's config_dir replaces the token file (sandbox_cmd).
    # Anywhere else it does not start (pool_off_sandbox).
    cpus = agent_cpus(id)
    cdir = current_pool().get("config_dir") if use_token else None
    if id and in_agent_root(wt):   # B1: the agent runs as bark-agent in its sandbox; tokens come from its own files
        try: cmd = sandbox_cmd(id, wt, cmd, "bqa", etherscan=etherscan_item(id), **({"claude_dir": cdir} if cdir else {}),
                               **({"codex_home": CODEX_HOME_AGENT} if codex else {}))
        except AgentTokenRefused as e: return refuse_call(id, json_out, f"agent token check failed: {e} (queue-28, Q8); no agent session started")
        except SandboxRefused as e: return refuse_call(id, json_out, f"sandbox binds refused: {e} (queue-20, agent_user.own_worktree_only); no agent session started")
        if cpus: cmd = cmd[:cmd.index("--")] + ["-p", f"CPUAffinity={cpus.replace(',', ' ')}"] + cmd[cmd.index("--"):]
        pf = P("state", id, "agent.pid")
        with open(json_out, "w") as out, open(json_out[:-5] + ".err", "w") as err:
            p = subprocess.Popen(cmd, cwd="/", stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            feed_stdin(p, stdin_text)
            open(pf, "w").write(f"{p.pid}\n")
            try: return wait_agent_process(p, json_out, wt, id=id, sandboxed=True, poll_s=poll_s, inactivity_min=inactivity_min, sid=sid, watch_transcripts=use_token)
            finally:
                try: os.remove(pf)
                except Exception: pass
    if id and sandbox_required():   # queue-28 (Q8 A point 3): an agent session outside the sandbox would run as bark: refused
        return refuse_call(id, json_out, f"its worktree {wt} is outside the bark-agent sandbox, so this agent call would run as bark; "
                                         "agent_user.require_sandbox is on (queue-28, Q8)")
    if cdir: return pool_off_sandbox(id, json_out)
    env = dict(os.environ); env.update(env_extra or {})
    if id and P("guard") not in env.get("PATH", "").split(":"):   # read-only gh for every agent (9 Dec); OpenCode has guard/ (gh + git) instead
        if os.path.isfile(P("guard", "ro", "gh")): env["PATH"] = P("guard", "ro") + ":" + env.get("PATH", "")
        else: log(f"{id}: warning: {P('guard', 'ro', 'gh')} does not resolve (the installed v2 gh guard is missing); this agent has no PATH gh guard")
    if etherscan_item(id):
        try:
            for line in open(ETHERSCAN_ENV, encoding="utf-8"):
                if line.startswith("ETHERSCAN_API_KEY="): env["ETHERSCAN_API_KEY"] = line.split("=", 1)[1].strip()
        except Exception: pass
    if id:   # audit 2026-12-09: tests left ~40k temp folders a day in RAM-backed /tmp; each item gets its own, removed when it ends
        tdir = item_tmpdir(id); os.makedirs(tdir, exist_ok=True); env["TMPDIR"] = tdir
    if use_token:
        cmd = ["bash", "-c", 'set -a; [ -f "$HOME/.config/bark/claude.env" ] && . "$HOME/.config/bark/claude.env"; set +a; exec "$@"', "_"] + cmd
    if cpus: cmd = ["taskset", "-c", cpus] + cmd
    nv = int(SETTINGS.get("agent_nice", 0) or 0)
    if id and nv > 0 and shutil.which("nice"): cmd = ["nice", "-n", str(nv)] + (["ionice", "-c2", "-n", "6"] if shutil.which("ionice") else []) + cmd   # agents yield to CI and interactive work
    pf = P("state", id, "agent.pid") if id else None
    with open(json_out, "w") as out, open(json_out[:-5] + ".err", "w") as err:
        p = subprocess.Popen(cmd, cwd=wt, env=env, stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        feed_stdin(p, stdin_text)
        if pf: open(pf, "w").write(f"{p.pid}\n")
        try: return wait_agent_process(p, json_out, wt, id=id, sandboxed=False, poll_s=poll_s, inactivity_min=inactivity_min, sid=sid, watch_transcripts=use_token)
        finally:
            if pf:
                try: os.remove(pf)
                except Exception: pass
def pool_off_sandbox(id, json_out):
    """queue-60: this fails closed.
    A second pool's login is in the agent home.
    Only the sandbox reaches that home.
    Run as bark, Claude would load the first pool's token.
    That would bill the wrong account.
    So the call fails with a reason instead.
    pool_fit_wt keeps this from happening."""
    why = f"Claude pool {current_pool()['name']} runs only in the bark-agent sandbox"
    with open(json_out, "w") as out: json.dump({"is_error": True, "result": why}, out)
    with open(json_out[:-5] + ".err", "w") as err: err.write(why + "\n")
    log(f"{id}: {why}"); return 1
def refuse_call(id, json_out, why):
    """queue-28: an agent call that does not start, shaped like a failed one (as in pool_off_sandbox): rc 1, the reason as
    the result. The reason names paths and settings only."""
    with open(json_out, "w") as out: json.dump({"is_error": True, "result": why}, out)
    with open(json_out[:-5] + ".err", "w") as err: err.write(why + "\n")
    log(f"{id}: {why}"); return 1
def pool_fit_wt(id, wt):
    """queue-60: an item on a second pool needs the agent root.
    Outside it, its agents would run as bark.
    So it moves to the first pool before any agent call.
    The move is recorded in state/<id>/pool.
    Dry runs start no agent, so they keep their pool."""
    p = current_pool()
    if DRY or not p.get("config_dir") or in_agent_root(wt): return
    first = first_pool(); pool_rescope(first); sset(id, "pool", first["name"])
    log(f"{id}: Claude pool {p['name']} -> {first['name']} (worktree outside the sandbox)")
def pool_limit_log(id, provider, until, fable=False):
    """queue-60: with several pools, log which Claude pool a limit paused."""
    if provider != "claude" or not multi_pool(): return
    name = current_pool()["name"]
    log(f"{id}: Fable out on Claude pool {name} until {until}" if fable else f"{id}: Claude pool {name} is paused until {until}")
class PoolPaused(Exception):
    """queue-60: the item's Claude pool is paused (pool_hand_back).
    Its worker ends; run_item puts the row back in the queue."""
def pool_hand_back(id, kind):
    """queue-60: with several Claude pools, a row never sleeps on a paused pool.
    A worker that sleeps holds its lane all that time.
    The total cap counts it, so the other pool could starve.
    So this raises PoolPaused before the wait instead.
    kind is "claude" (the pool's pause) or "fable" (its Fable pause).
    Rows on a Claude or Haiku lane do this (impl_pool_of).
    With one pool, or for an OpenCode row, the worker waits as before."""
    if not (multi_pool() and time.time() < pause_until(kind) and impl_pool_of(id) == "claude"): return
    at = datetime.datetime.fromtimestamp(pause_until(kind)).astimezone().strftime("%H:%M %Z"); name = current_pool()["name"]
    raise PoolPaused(f"Claude pool {name} is paused until {at}" if kind == "claude" else f"Fable is out on the Claude pool {name} until {at}")
def read_result(json_out):
    """Parse Claude output. Accepts the classic single JSON object (`--output-format json`) and
    stream-json NDJSON, preferring the final `type=result` event so existing callers keep the same fields."""
    try: raw = open(json_out, encoding="utf-8", errors="replace").read()
    except Exception: return {}
    try:
        d = json.loads(raw)
        if isinstance(d, dict): return d
    except Exception:
        pass
    last, result_ev = {}, None
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"): continue
        try: obj = json.loads(line)
        except Exception: continue
        if not isinstance(obj, dict): continue
        last = obj
        if obj.get("type") == "result": result_ev = obj
    d = result_ev or last
    if d: return d
    return {"result": raw[-4000:]}
def read_codex(json_out):
    """queue-65: `codex exec --json` prints one JSON event per line (codex-cli 0.179.0): thread.started, turn.started,
    item.started / item.updated / item.completed, turn.completed (with usage), turn.failed (error.message) and error (message).
    Folded into {result, is_error, usage, api_error}:
    - result: the text of the last completed agent_message item, the agent's final answer;
    - usage: every turn's tokens added up, cached_input_tokens as the cache read;
    - api_error: codex's own error messages (error events, turn.failed, error items), which codex_failure reads;
    - is_error: a turn failed, or no turn completed (a killed run, a crash, an event stream codex changed): fail closed.
    No cost is ever read or recorded: the ChatGPT 100 Pro subscription has no per-call price, so the cost row stays unpriced."""
    text, errs, tok, done, failed = None, [], {}, False, False
    try: lines = open(json_out, encoding="utf-8", errors="replace").read().splitlines()
    except Exception: lines = []
    def num(v): return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    def msg(o): return str((o.get("message") if isinstance(o, dict) else o) or "")[:600]
    for l in lines:
        try: e = json.loads(l)
        except Exception: continue
        if not isinstance(e, dict): continue
        t = e.get("type")
        if t == "item.completed":
            item = e.get("item") if isinstance(e.get("item"), dict) else {}
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str): text = item["text"]
            elif item.get("type") == "error": errs.append(msg(item))
        elif t == "turn.completed":
            done = True; u = e.get("usage") if isinstance(e.get("usage"), dict) else {}
            for k, dk in (("input_tokens", "input_tokens"), ("output_tokens", "output_tokens"), ("cached_input_tokens", "cache_read_input_tokens")):
                tok[dk] = tok.get(dk, 0) + num(u.get(k))
        elif t == "turn.failed": failed = True; errs.append(msg(e.get("error")))
        elif t == "error": errs.append(msg(e))
    errs = [x for x in errs if x]
    d = {"result": text if text is not None else "; ".join(errs), "usage": tok, "api_error": " | ".join(errs)[:3000]}
    if failed or not done: d["is_error"] = True
    return d
def read_opencode(json_out):
    """opencode --format json emits one JSON event per line; fold it into {result,is_error,usage}."""
    text, err, tok, retry = [], None, {}, None
    try: lines = open(json_out, encoding="utf-8", errors="replace").read().splitlines()
    except Exception: lines = []
    for l in lines:
        try: e = json.loads(l)
        except Exception: continue
        t = e.get("type"); part = e.get("part") or {}
        if t == "text": text.append(part.get("text", ""))
        elif t == "error":
            eo = e.get("error") or e
            err = json.dumps(eo)[:400]
            if isinstance(eo, dict) and eo.get("retryAfterMs"): retry = float(eo["retryAfterMs"]) / 1000.0
            m = re.search(r"resets in [^.)\\\"]{1,40}", json.dumps(eo))
            if m: err = err + " " + m.group(0)
        elif t == "step_finish":
            k = part.get("tokens") or {}
            tok["input_tokens"] = tok.get("input_tokens", 0) + k.get("input", 0); tok["output_tokens"] = tok.get("output_tokens", 0) + k.get("output", 0)
    d = {"result": "".join(text) or (err or ""), "usage": tok}
    if err: d["is_error"] = True
    if retry: d["__retry_after_s"] = retry   # audit 2026-12-08: the pool slept 30 minutes at a time although the error named the reset
    return d
# queue-03 (research-12 F7/F8): costs/all.tsv names the model and effort that really ran (the Fable->Opus fallback, the M11 pacing
# switch, an effort boost and the claude wrapper's xhigh->high clamp included) and the pool, and gets no row for a usage-limit
# error. effort and pool were added after cost_usd, so rows written before them still line up; the header is upgraded in place.
COST_COLS = ["time", "item", "phase", "model", "input", "output", "cache_read", "cost_usd", "effort", "pool"]
def effective_effort(eff):
    """The effort an agent call really runs at. OpenCode: the reasoning variant passed with the model (owner 9 Dec 21:04), or "-".
    Claude: the claude wrapper (hooks/claude-wrapper.sh) runs xhigh/max as high, and as xhigh only for a run the runner granted
    xhigh (queue-21: eff["effort_grant"], set by _run_agent from run_effort; a T3 xhigh boost grants every non-Haiku run)."""
    if not eff: return "-"
    if eff.get("runner") == "opencode":
        m = oc_model_arg(eff)
        return m.split("#", 1)[1] if "#" in m else "-"
    e = str(eff.get("effort") or "high")
    if eff.get("runner") == "codex": return capped_effort(e, eff.get("model"), "codex")   # codex: no wrapper clamp; capped_effort decides (xhigh at most)
    if e in ("xhigh", "max"):
        e = "xhigh" if eff.get("effort_grant") == "xhigh" or (boost_effort(eff.get("model")) in ("xhigh", "max") and "effort_grant" not in eff) else "high"
    return capped_effort(e, eff.get("model"), eff.get("runner"))   # queue-65: Fable never above high (Astra/codex: xhigh at most, 22 Dec 2026)
def eff_pool(eff): return (eff or {}).get("pool") or provider_of(eff)   # claude / opencode / haiku (Haiku's own lane pool)
def log_cost(id, phase, who, d, effort="", pool=""):
    u = d.get("usage") or {}
    os.makedirs(P("costs"), exist_ok=True)
    f = P("costs", "all.tsv"); head = "\t".join(COST_COLS) + "\n"
    with LOCK:
        if os.path.exists(f):
            with open(f) as fh: first = fh.readline()
            if first.startswith("time\t") and first != head:   # a ledger from before queue-03: upgrade the header line only
                rest = open(f).read()[len(first):]
                with open(f + ".tmp", "w") as fh: fh.write(head + rest)
                os.replace(f + ".tmp", f)
        new = not os.path.exists(f)
        with open(f, "a") as fh:
            if new: fh.write(head)
            fh.write("\t".join(str(x) for x in [now_s(), id, phase, who, u.get("input_tokens", ""), u.get("output_tokens", ""),
                     u.get("cache_read_input_tokens", ""), d.get("total_cost_usd", ""), effort, pool]) + "\n")
def dry_agent(id, role, json_out, attempt):
    time.sleep(float(os.environ.get("BQ_STUB_SECONDS", "2")))
    d = {"is_error": False, "total_cost_usd": 0, "usage": {}}
    # queue-08 tests: an id with the words `leak` and the role (leak-review-x) makes that role's stub output carry the text in
    # BQ_DRY_LEAK (a fake key shape the test builds at run time; no key-shaped text is kept in the repository)
    leak = os.environ.get("BQ_DRY_LEAK", "") if {"leak", role} <= set(id.split("-")) else ""
    if "rl" in id.split("-") and role == "implement" and attempt == 0:
        d.update(is_error=True, api_error="usage_limit_reached", result="You've hit your 5-hour limit · resets 9:10pm (Europe/Stockholm)",
                 __fake_reset_epoch=time.time() + float(os.environ.get("BQ_FAKE_RESET_SECONDS", "6")))
    elif role == "research":
        open(report_path(id), "w").write("# dry-run research report for " + id + "\n" + "x" * 300 + ("\n" + leak if leak else ""))
        d["result"] = f"REPORT {id}"
    elif role == "review":
        n = int(sget(id, "dry-reviews", "0")); sset(id, "dry-reviews", n + 1)
        blk = 1 if ("fix" in id.split("-") and n == 0) else 0
        d["result"] = f"# review (dry run)\n{leak + chr(10) if leak else ''}REVIEW {id} blocking={blk} residual-high=0 note=dry"
    else:
        d["result"] = (leak + "\n" if leak else "") + f"DONE {id}"
    json.dump(d, open(json_out, "w"))
    return 0
def phase_label(tag):
    """implement / fix round N / review round N, reviewer M (a `b` suffix is the retry for a missing verdict line)."""
    m = re.fullmatch(r"review(\d+)(?:-r(\d+))?(b?)", tag or "")
    if m: return f"review round {m.group(1)}, reviewer {m.group(2) or 1}" + (" (verdict retry)" if m.group(3) else "")
    m = re.fullmatch(r"fix(\d+)", tag or "")
    return f"fix round {m.group(1)}" if m else str(tag)
def phase_text(tag, eff):
    return f"{phase_label(tag)} on {eff.get('model')} ({effective_effort(eff)}, {eff_pool(eff)} pool)" + \
           ({"fable": ", Fable-limit fallback", "fable-pace": ", Fable paced (M11)"}.get(eff.get("fallback"), "")) + pool_note(eff_pool(eff))
LAST_EFF = {}  # item id -> the runner entry its last agent call actually used (differs from the item's model during the Fable fallback)
RESUME_PROMPT = ("You were interrupted before you finished (a usage limit or a runner restart). Your instructions have not changed. "
                 "Run `git status` and `git diff` to see what is already in the worktree, then continue the task from where you stopped "
                 "and finish it. End with the same final line the original instructions ask for.")
def run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    """Returns (ok, result_text). Handles usage-limit pauses by waiting and retrying (not counted as a fix round).
    Claude phases keep their session: state/<id>/session-<tag> holds the session id while the phase is unfinished, so a retry
    after a usage limit, or after a runner restart, resumes the same conversation with its memory (audit 2026-12-08). If the
    session cannot be resumed, the phase starts fresh with the resume note; the worktree keeps the work either way.
    queue-08: the command comes from agent_cmd (least privilege per role; `report` is a research item's report file), and the
    transcript is scanned for secret shapes, and redacted in place, before anything is read from it."""
    sdir(id); os.makedirs(LOGS, exist_ok=True)
    try: return _run_agent(id, role, runner, wt, prompt, tag, resume_note, report)
    finally: sdel(id, "phase")   # queue-03: state/<id>/phase names only an agent call that is running or waiting
def _run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    json_out = P("logs", id, f"{tag}.json"); os.makedirs(P("logs", id), exist_ok=True)
    provider = provider_of(runner); skey = f"session-{tag}"; prev_st = None; unknown_n = 0; overload_n = 0
    codex = runner.get("runner") == "codex"; why_last = ""   # queue-65
    for attempt in range(SETTINGS["rate_limit_max_retries"]):
        sset(id, "phase", phase_text(tag, runner))
        # queue-60: with several pools the row gives back its lane rather than wait here.
        # A limit with no reset time still waits, so max_unknown_limit_retries still ends it.
        if not unknown_n and provider == "claude": pool_hand_back(id, "claude")
        wait_pause(id, provider, phase_label(tag))
        if prev_st:  # back from a usage-limit pause: show the real phase again, not "rate-limited"
            setstatus(id, prev_st, "resumed after the usage-limit pause"); prev_st = None
        p = prompt if attempt == 0 else prompt + "\n\n" + resume_note
        if etherscan_item(id): p += ETHERSCAN_NOTE
        sid = sget(id, skey) if runner.get("runner") == "claude" else None
        resuming = bool(sid)
        if runner.get("runner") == "claude" and not sid:
            sid = str(uuid.uuid4()); sset(id, skey, sid)
        if resuming: log(f"{id}: resuming the interrupted {tag} session {sid[:8]} (it keeps its memory)")
        eff = runner
        # owner 9 Dec P4: no Opus fallback for these (unless the 9 Dec 21:45 stand-in is on); queue-65: never for Gate B (gate_b_rereview)
        if fable_only(id) and (not fable_standin() or gate_b_rereview(id)):
            if not unknown_n and provider == "claude": pool_hand_back(id, "fable")   # queue-60: as above, for its pool's Fable pause
            wait_pause(id, "fable", phase_label(tag))
        if runner.get("runner") == "claude" and "fable" in str(runner.get("model")) and time.time() < pause_until("fable") and \
                (not fable_only(id) or (fable_standin() and not gate_b_rereview(id))):
            eff = dict(runner, model="opus", effort="high", fallback="fable")  # owner 2026-12-08 11:51: Fable limit -> same task on Opus 5.5 high
            log(f"{id}: Fable limit active; running {tag} on opus (high) instead")
        elif runner.get("runner") == "claude" and "fable" in str(runner.get("model")) and fable_pace_mode() == "priority" and \
             not fable_only(id) and not fable_reserve_item(id):
            eff = dict(runner, model="opus", effort="high", fallback="fable-pace")   # owner 9 Dec M11: Fable kept for P4 re-reviews and money work (queue-38: + settings.fable_paths)
            log(f"{id}: Fable paced (M11 priority mode); running {tag} on opus (high) instead")
        grant = nonce = None
        if runner.get("runner") == "claude":
            # queue-21: the runner decides the effort of this run (high, or xhigh for CRITICAL work and boosts) and grants xhigh to
            # this session only; the claude wrapper honours nothing else. Header and cost rows name the effort that really ran.
            want, ewhy = run_effort(id, eff)
            if want == "xhigh":
                grant, nonce = write_effort_grant(sid, id)
                eff = dict(eff, effort="xhigh", effort_grant="xhigh", effort_why=ewhy) if grant else dict(eff, effort_grant=None)
                if grant and not resuming: log(f"{id}: {tag} runs at xhigh ({ewhy})")
            else:
                eff = dict(eff, effort_grant=None)
        sset(id, "phase", phase_text(tag, eff))
        cmd, env_extra = agent_cmd(id, role, runner, eff, wt, p, sid, resuming, report)
        if runner["runner"] == "claude" and not SETTINGS.get("claude_guardrails", True):
            log(f"{id}: {tag}: settings claude_guardrails is false: this agent runs with the flags from before queue-08 (queue home added, no secret denies)")
        if runner["runner"] == "opencode":
            why = install_opencode_config(wt)
            if why:   # no OpenCode run without its deny rules in place
                log(f"{id}: OpenCode not started for {tag}: its permission configuration is not in place ({why})")
                return False, f"OpenCode permission configuration not in place: {why}"
            why = gh_guard_missing()
            if why:   # no OpenCode run without the PATH gh guard (the second layer)
                log(f"{id}: OpenCode not started for {tag}: the gh guard is missing ({why})")
                return False, f"OpenCode gh guard missing: {why}"
        t_run = time.time()   # queue-36: a research report written after this is the report of this run
        try:
            if DRY:
                with open(P("state", id, f"dry-cmd-{tag}.json"), "w") as f:
                    json.dump({"cmd": cmd, "env": env_extra, "cwd": wt, "effort_grant": " ".join(open(grant).read().split()[:3]) if grant else None}, f)
                rc = dry_agent(id, role, json_out, attempt)
            elif runner["runner"] == "claude":
                rc = run_cmd(cmd, wt, json_out, use_token=True, id=id, stdin_text=nonce + "\n" if nonce else None, sid=sid)
            elif codex:
                rc = run_cmd(cmd, wt, json_out, id=id, codex=True)
            else:
                rc = run_cmd(cmd, wt, json_out, env_extra=env_extra, id=id)
        finally: drop_effort_grant(grant)   # the grant lives exactly as long as this agent call
        # queue-08: scan and redact the transcript before the result, the error text or anything made from them is read, logged,
        # stored or posted. A hit is recorded in state/<id>/secret-hit; the item then ends blocked (secret_gate).
        secret_sweep(id, [json_out, json_out[:-5] + ".err"])
        d = (read_opencode(json_out) if runner["runner"] == "opencode" else read_codex(json_out) if codex else read_result(json_out)) if not DRY else read_result(json_out)
        denied = d.get("permission_denials") if isinstance(d, dict) else None
        if isinstance(denied, list) and denied:   # shows T3 that the deny rules fire, and what a legitimate task ran into
            names = sorted({str(x.get("tool_name") or "?") for x in denied if isinstance(x, dict)})
            log(f"{id}: {tag}: {len(denied)} tool call(s) refused by the permission rules ({', '.join(names)[:120]}); details in {relhome(json_out)}")
        LAST_EFF[id] = eff
        text = str(d.get("result", ""))
        try: err_text = open(json_out[:-5] + ".err", encoding="utf-8", errors="replace").read()[-3000:]
        except Exception: err_text = ""
        # queue-65: a codex run is classified from codex's own errors (codex_failure); a lost login pauses just like a limit
        cfail = codex_failure(d, err_text, rc) if codex else ""
        limited = cfail in ("limit", "auth") if codex else \
            is_limit_error(d, text, err_text, rc, report_written=role == "research" and report_written(report, since=t_run))
        if limited:   # queue-03 (research-12 F8): a usage-limit error is not booked as spend (0 tokens; the CLI still reports a cost)
            log(f"{id}: {tag}: {'codex login error' if cfail == 'auth' else 'usage-limit error'}; no cost row"
                + ("" if codex else f" (the CLI reported cost_usd={d.get('total_cost_usd', '')!s:.12})"))
        else:
            # queue-65: a codex row is always unpriced (ChatGPT 100 Pro subscription, no per-call price), whatever a stub may report
            log_cost(id, tag, eff["model"] + ({"fable": " (fable fallback)", "fable-pace": " (fable paced, M11)"}.get(eff.get("fallback"), "")),
                     dict(d, total_cost_usd="") if codex else d, effective_effort(eff), eff_pool(eff))
        if codex and not cfail and rc == 0 and not d.get("is_error"): codex_login_clear()   # a codex call got through: its login works
        if not DRY and (cfail == "busy" or (not codex and is_overload(d, err_text, rc))):
            overload_n += 1
            if overload_n > SETTINGS.get("max_overload_retries", 8):
                sdel(id, skey); return False, f"API overloaded {overload_n} times in a row during {tag}; giving up"
            wait_s = min(60 * overload_n, 300)
            log(f"{id}: API overloaded during {tag} (transient, not a usage limit); retrying in {wait_s} s ({overload_n})")
            time.sleep(wait_s); continue   # the session id stays: the retry resumes it
        overload_n = 0
        # queue-65 (Gate B): an item that a codex runner implemented needs a real Fable 5.2 review; the R7 Opus stand-in never fills it
        if role == "review" and eff.get("fallback") == "fable" and (not fable_standin() or provider_of(item_runner(queue_row(id) or {}) or {}) == "codex") \
                and not sget(id, "needs-fable-review") and money_item(id):
            # money_item fails closed: unknown changed files count as money (rev-bq-07 bq7-002)
            sset(id, "needs-fable-review", now_s())   # rev-bq-03 bq3-005: P4 hold until a Fable re-review is clean
            log(f"{id}: money-path review ran on opus while Fable is out; the PR stays in-progress until a Fable re-review (P4)")
        if limited and cfail == "auth":
            # queue-65: codex lost its login (401, token_expired, a refresh token gone). Only T3 can fix that (the howto), so the
            # codex pool pauses for codex_login_wait_min and the item resumes by itself once a later try gets through.
            words = (CODEX_AUTH_RE.search(" ".join([str(d.get("api_error") or ""), err_text[-1500:]])) or [""])[0]
            try: wait_min = max(5, min(int(SETTINGS.get("codex_login_wait_min", 60)), 24 * 60))
            except (TypeError, ValueError): wait_min = 60
            ep = time.time() + wait_min * 60; why_last = "codex login needed"
            set_pause(ep, "codex"); codex_login_mark(words or "login failed")
            until = datetime.datetime.fromtimestamp(ep).astimezone().strftime('%F %H:%M %Z')
            log(f"{id}: codex login needed during {tag} ({words or 'login failed'}); pausing the codex pool until {until}. T3: log bark-agent in "
                f"again (CODEX_HOME={CODEX_HOME_AGENT} codex login, docs/howto.d/queue-65-codex-astra-runner.md)")
            st0 = status(id)
            if st0 and st0 != "rate-limited": prev_st = st0
            setstatus(id, "rate-limited", f"codex login needed; the codex pool is paused until {until} and resumes by itself once the login works")
            continue
        if limited:
            if codex:   # queue-65: the reset time is read from codex's own errors only, never from the agent's answer
                ra = codex_reset_after(" ".join([str(d.get("api_error") or ""), err_text]))
                if ra: d["__retry_after_s"] = ra
                text_for_reset = " ".join([str(d.get("api_error") or ""), err_text])
            else: text_for_reset = text + " " + err_text
            why_last = f"{provider} usage limit"
            ep = d.get("__fake_reset_epoch") or (time.time() + d["__retry_after_s"] if d.get("__retry_after_s") else None) or parse_reset(text_for_reset)
            known = bool(ep)
            unknown_n = 0 if known else unknown_n + 1
            if unknown_n > SETTINGS.get("max_unknown_limit_retries", 6):
                sdel(id, skey); return False, f"usage-limit message without a reset time {unknown_n} times in a row; giving up: {(text or err_text)[:120]}"
            ep = (ep + 120) if ep and not d.get("__fake_reset_epoch") else (ep or time.time() + 1800)
            until = datetime.datetime.fromtimestamp(ep).astimezone().strftime('%F %H:%M %Z') + ("" if known else " (reset time not given; trying again in 30 minutes)")
            if provider == "claude" and "fable" in str(eff.get("model")):
                set_pause(ep, "fable"); pool_limit_log(id, provider, until, fable=True)
                if fable_only(id) and (not fable_standin() or gate_b_rereview(id)): log(f"{id}: Fable limit hit during {tag}; this item waits for Fable until {until}"); continue
                log(f"{id}: Fable limit hit during {tag}; switching Fable work to opus (high) until {until}")
                continue
            set_pause(ep, provider); pool_limit_log(id, provider, until)
            log(f"{id}: {provider} usage limit hit during {tag}; pausing the {provider} pool until {until} ({(text or err_text)[:90]})")
            st0 = status(id)
            if st0 and st0 != "rate-limited": prev_st = st0
            setstatus(id, "rate-limited", f"{provider} usage limit until {until}; resumes automatically from where it stopped")
            continue   # the session id stays in state/<id>/session-<tag>: the next attempt resumes it
        if resuming and (rc != 0 or d.get("is_error")) and re.search(r"No conversation found|session .{0,40}not found|invalid session", err_text + " " + text, re.I):
            # the old session could not be resumed (missing or damaged transcript): start this phase fresh; the worktree keeps the work
            log(f"{id}: could not resume the {tag} session {sid[:8]} ({(err_text or text)[-120:].strip()}); starting the phase fresh from the worktree")
            sdel(id, skey); continue
        sdel(id, skey)   # phase over (finished or really failed)
        if rc != 0 or d.get("is_error"):
            return False, text or f"rc={rc}"
        return True, text if text else ""
    return False, "gave up after repeated usage limits" + (f" (last: {why_last})" if why_last else "")
def worktree_of_branch(repo_path, branch):
    r = git(repo_path, "worktree", "list", "--porcelain")
    cur = None
    for line in r.stdout.splitlines():
        if line.startswith("worktree "): cur = line[9:]
        elif line == f"branch refs/heads/{branch}" and cur and os.path.isdir(cur): return cur
    return None
def adopt_migratable(it, wt, branch):
    """An adopted bark-owned worktree can continue as bark-agent only when nothing would be lost: Claude runner, not a programs item
    (unless programs_enabled), setting agent_user.adopted on, the tree clean (no uncommitted or untracked files) and its HEAD equal to
    origin/<branch> on GitHub. Otherwise it keeps running as bark exactly as before."""
    cfg = SETTINGS.get("agent_user", {})
    try:
        if DRY or not cfg.get("enabled") or not cfg.get("adopted"): return False
        if (item_runner(it) or {}).get("runner") not in ("claude", "codex"): return False   # queue-65: codex runs only as bark-agent
        if cfg.get("exclude_areas_re") and not cfg.get("programs_enabled") and re.search(cfg["exclude_areas_re"], it.get("areas", "")): return False
        if not os.path.isdir(wt): return False
        if sget(it["id"], "wt-started") and in_agent_root(sget(it["id"], "wt-started")): return False
        if git(wt, "status", "--porcelain").stdout.strip(): return False
        head = git(wt, "rev-parse", "HEAD").stdout.strip()
        rem = git(wt, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
        return bool(head) and bool(rem) and rem[0] == head
    except Exception: return False
# ---------- no agent session as bark (queue-28; owner Q8 A point 3) ----------
class SandboxRequired(RuntimeError):
    """queue-28: the item would run as bark while agent_user.require_sandbox is on. run_item puts it back in the queue."""
_MIGRATE_SEEN = {}
MIGRATE_TTL = 300   # adopt_migratable reads git status and ls-remote, so the scheduler asks it again at most every 5 minutes
def sandbox_plan(it, now=None):
    """queue-28: (sandboxed, why) for an item, by prepare_wt's own choice of worktree: an adopted worktree (moved into the agent
    root only when adopt_migratable), the worktree of an earlier run of its branch, else a new one where agent_mode_for puts it.
    `why` names what keeps it outside the bark-agent sandbox ("" when it is in)."""
    id, cfg = it["id"], SETTINGS.get("agent_user") or {}
    if it.get("adopt") not in ("-", "", None):
        awt, _, abr = str(it["adopt"]).partition("|")
        if in_agent_root(awt): return True, ""
        now = now or time.time(); seen = _MIGRATE_SEEN.get((id, awt, abr))
        if not seen or now - seen[0] >= MIGRATE_TTL: seen = _MIGRATE_SEEN[(id, awt, abr)] = (now, adopt_migratable(it, awt, abr))
        if seen[1]: return True, ""
        return False, (f"adopted worktree {awt} cannot move into the bark-agent sandbox (that needs a Claude or a codex runner, agent_user.adopted on, "
                       f"no programs areas unless programs_enabled, a clean tree and its HEAD pushed to origin/{abr})")
    if sget(id, "branch"):   # prepare_wt reuses the worktree of the earlier run, or else bark's default path
        wt = sget(id, "wt-started") or f"/home/bark/code/wt/bq-{id}"
        if in_agent_root(wt): return True, ""
        return False, f"its branch {sget(id, 'branch')} lives in {wt}, outside the bark-agent sandbox (an earlier run as bark)"
    if agent_mode_for(it): return True, ""
    runner = (item_runner(it) or {}).get("runner")
    if not cfg.get("enabled"): return False, "agent_user.enabled is off"
    if runner == "opencode": return False, "OpenCode items run as bark until bark-agent gets an OpenCode login of its own"
    if runner not in ("claude", "codex"): return False, f"runner {runner or 'unknown'} has no bark-agent mode"
    if any(fnmatch.fnmatch(id, g) for g in cfg.get("exclude", [])): return False, "the item is in agent_user.exclude"
    if cfg.get("exclude_areas_re") and re.search(cfg["exclude_areas_re"], it.get("areas", "")):
        return False, "programs item: its agents run as bark until agent_user.programs_enabled is on"
    return False, f"kind {kind_of(it)} is not in the bark-agent rollout (agent_user.kinds and agent_user.items)"
def bark_run_reason(it, now=None):
    """queue-28: the reason an item waits instead of starting, while agent_user.require_sandbox is on and the item's agents would
    run as bark (sandbox_plan); None otherwise, and always None in a dry run, which starts no agent."""
    if DRY or not sandbox_required(): return None
    ok, why = sandbox_plan(it, now)
    return None if ok else (f"waits for the sandbox: {why}; its agents would run as bark, and agent_user.require_sandbox is on "
                            "(queue-28, Q8: no agent session as bark)")
def codex_run_reason(it, now=None):
    """queue-65: the reason a codex item waits instead of starting: codex runs only in the bark-agent sandbox (its login is in the
    agent home; run_cmd refuses anywhere else), whatever agent_user.require_sandbox says. None when it can run there, for any
    other runner, and in a dry run, which starts no agent."""
    if DRY or (item_runner(it) or {}).get("runner") != "codex": return None
    ok, why = sandbox_plan(it, now)
    return None if ok else (f"waits for the sandbox: {why}; codex items run only as bark-agent, whose home holds the codex login "
                            "(queue-65)")
class StartAborted(RuntimeError):
    """prepare_wt refused to start an item in a reused worktree (queue-09); nothing in that worktree was changed."""
def sync_reused_wt(id, wt, branch, own=False):
    """queue-09 (T3 t232, 11 Dec 2026): a reused worktree starts from origin/<branch>, never from a stale tree. A continuation
    started in another item's worktree still at 31c443d while origin had T3's merge 1632c71, and push() re-committed the stale
    tree on top of origin, undoing the merge in the tree. Fails closed (StartAborted, nothing changed) when:
    - `git fetch origin <branch>` fails (the tree may be stale), or the worktree does not have <branch> checked out;
    - not own (another item's worktree, an adopted one, a worktree made from a local branch): there is any local commit not on
      origin/<branch>, any uncommitted tracked change or any untracked file that is not ignored, or <branch> is not on origin;
    - own (the item's own worktree of an interrupted earlier run, whose unpushed commits and edits are what the resume continues
      and are kept): the worktree and origin diverged, or it is behind with edits a fast-forward would overwrite.
    Otherwise a worktree behind origin is synced: `git reset --hard origin/<branch>` (nothing local to lose; a fast-forward
    merge for an own worktree with edits), and the old and new SHA are logged."""
    def abort(why):
        log(f"{id}: start aborted in {wt}: {why}; nothing in the worktree was changed (queue-09)"); raise StartAborted(why)
    def lines(r): return [x for x in r.stdout.splitlines() if x.strip()]
    def few(xs): return ", ".join(xs[:8]) + (f" (+{len(xs) - 8} more)" if len(xs) > 8 else "")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    if cur != branch: abort(f"the worktree has {cur or 'a detached HEAD'} checked out, not {branch}")
    f = git(wt, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    if f.returncode != 0:
        if git(wt, "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}").returncode != 2:   # 2: reachable, no such branch
            abort(f"git fetch origin {branch} failed ({' '.join(f.stderr.split())[:200] or 'rc ' + str(f.returncode)}); the tree may be stale")
        if not own: abort(f"{branch} is not on origin, so the worktree cannot be shown to be current")
        log(f"{id}: {branch} is not on origin yet; the item's own worktree is kept as it is"); return
    remote = git(wt, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}^{{commit}}").stdout.strip()
    head = git(wt, "rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.strip()
    lc, bc = git(wt, "log", "--format=%h %s", f"{remote}..HEAD"), git(wt, "rev-list", "--count", f"HEAD..{remote}")
    st = git(wt, "status", "--porcelain")   # tracked changes, and untracked files that are not ignored ('??')
    if not remote or not head or lc.returncode or bc.returncode or st.returncode:
        abort(f"could not compare the worktree with origin/{branch} ({(lc.stderr or bc.stderr or st.stderr).strip()[:200]})")
    local, behind = lines(lc), int(bc.stdout.strip() or 0)
    tracked = [x[3:] for x in lines(st) if not x.startswith("??")]; untracked = [x[3:] for x in lines(st) if x.startswith("??")]
    if own:
        if not behind:
            if local: log(f"{id}: own worktree keeps {len(local)} unpushed commit(s) of its earlier run on top of origin/{branch} ({remote[:8]})")
            return
        if local: abort(f"{len(local)} local commit(s) not on origin/{branch} ({few(local)}) and origin has {behind} commit(s) "
                        f"the worktree lacks (diverged, {head[:8]} vs {remote[:8]}); needs a hand merge")
    else:
        if local: abort(f"{len(local)} local commit(s) not on origin/{branch} ({remote[:8]}): {few(local)}")
        if tracked: abort(f"uncommitted tracked changes: {few(tracked)}")
        if untracked: abort(f"untracked files that are not ignored: {few(untracked)}")
        if not behind: return
    if tracked or untracked:   # own worktree only: git refuses (and changes nothing) if an edit would be overwritten
        r = git(wt, "merge", "-q", "--ff-only", remote)
        if r.returncode != 0: abort(f"behind origin/{branch} by {behind} commit(s) with uncommitted edits a fast-forward would touch ({r.stderr.strip()[:200]})")
    else:
        r = git(wt, "reset", "-q", "--hard", remote)
        if r.returncode != 0: why = f"git reset --hard {remote[:8]} failed: {r.stderr.strip()[:200]}"; log(f"{id}: start aborted in {wt}: {why}"); raise StartAborted(why)
    new = git(wt, "rev-parse", "HEAD").stdout.strip()
    if new != remote: why = f"the worktree is at {new[:8]} after the sync, not origin/{branch} ({remote[:8]})"; log(f"{id}: start aborted in {wt}: {why}"); raise StartAborted(why)
    log(f"{id}: worktree {wt} synced to origin/{branch}: {head[:8]} -> {new[:8]} ({behind} commit(s) behind; nothing local was lost)")
def prepare_wt(it, base, resume):
    id, repo = it["id"], REPOS[it["repo"]]
    date = datetime.date.today().isoformat()
    if it["adopt"] not in ("-", ""):
        wt, branch = it["adopt"].split("|", 1)
        if not in_agent_root(wt) and adopt_migratable(it, wt, branch):
            log(f"{id}: adopted worktree {wt} is clean and fully pushed; continuing on {branch} as bark-agent in {AGENT_ROOT}/wt/bq-{id} (9 Dec: no agent as bark)")
            wt = f"{AGENT_ROOT}/wt/bq-{id}"
    elif sget(id, "branch"):  # adopted PR branch, or the branch an earlier run created (possibly on another day)
        branch = sget(id, "branch"); wt = sget(id, "wt-started") or f"/home/bark/code/wt/bq-{id}"
    else:
        wt, branch = (f"{AGENT_ROOT}/wt/bq-{id}" if agent_mode_for(it) else f"/home/bark/code/wt/bq-{id}"), f"queue/{id}-{date}"
    if DRY:
        os.makedirs(wt if wt.startswith(HOME) else P("dry-wt", id), exist_ok=True); return (wt if wt.startswith(HOME) else P("dry-wt", id)), branch
    if not in_agent_root(wt) and sandbox_required():   # queue-28 (Q8 A point 3): no agent session or setup step as bark; nothing is touched yet
        raise SandboxRequired(f"waits for the sandbox: its worktree {wt} is outside the bark-agent sandbox, so its agents and its setup would run "
                              "as bark, and agent_user.require_sandbox is on (queue-28, Q8)")
    rpath = repo["path"]
    if in_agent_root(wt):
        rpath = agent_repo_path(it["repo"])
        if not os.path.isdir(os.path.join(rpath, ".git")):
            r = sh(agent_git_cmd(["clone", "-q", f"https://github.com/{repo['slug']}.git", rpath]), cwd="/")
            if r.returncode != 0: raise RuntimeError("agent clone failed: " + r.stderr.strip()[-300:])
    git(rpath, "fetch", "-q", "origin", base, check=True)
    # queue-09 (T3 t232): every worktree or local branch that already existed is synced to origin/<branch> before the agent
    # starts (sync_reused_wt); only one made fresh from origin here needs nothing. own: the item's own worktree of an earlier run.
    own = lambda: bool(resume and sget(id, "wt-started")) and os.path.realpath(sget(id, "wt-started")) == os.path.realpath(wt)
    if os.path.isdir(wt):  # resume, or an adopted worktree: trust the branch that is really checked out there
        cur = git(wt, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if cur and cur != "HEAD": branch = cur
        sync_reused_wt(id, wt, branch, own())
    else:
        other = worktree_of_branch(rpath, branch)
        if other:   # another item's worktree (a continuation): the incident of 11 Dec 2026 started here on a stale tree
            wt = other; sync_reused_wt(id, wt, branch, own())
        elif git(rpath, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
            git(rpath, "worktree", "add", "-q", wt, branch, check=True)   # a local branch can be as stale as a worktree
            sync_reused_wt(id, wt, branch, own())
        elif git(rpath, "fetch", "-q", "origin", f"{branch}:refs/remotes/origin/{branch}").returncode == 0:
            git(rpath, "worktree", "add", "-q", "-b", branch, wt, f"origin/{branch}", check=True)
        else:
            git(rpath, "worktree", "add", "-q", "-b", branch, wt, f"origin/{base}", check=True)
    # queue-09: the commit this run starts from; push() re-commits a tree only for a rewrite made after it (see push)
    sset(id, "run-base", git(wt, "rev-parse", "HEAD", check=True).stdout.strip())
    sset(id, "branch", branch)
    if repo.get("setup") and in_agent_root(wt):   # B1: no hard links into bark's files; install as bark-agent in the sandbox (queue-20: no token)
        if not os.path.isdir(os.path.join(wt, "node_modules")):
            def setup(plan):
                return subprocess.run(sandbox_cmd(id, wt, ["bash", "-c", plan.setup(BC_INSTALL) + " && mkdir -p dist"], "bqs", **plan.kw()), cwd="/", capture_output=True, text=True, timeout=1800)
            plan = bc_plan(it["repo"], wt, vc_node_major() if bc_cfg()["enabled"] else None, BC_INSTALL, mount=False)
            try: r = setup(plan)
            finally: plan.close()
            if r.returncode != 0 and plan.warm:
                log(f"{id}: setup with the build cache failed rc={r.returncode}: {scrub(' '.join((r.stderr or r.stdout).split())[-200:])}; again without it (PR-BQ-B)")
                r = setup(BcPlan())
            if r.returncode != 0: raise RuntimeError("sandbox setup (npm ci) failed: " + (r.stderr or r.stdout)[-300:])
    elif repo.get("setup"):
        r = sh(["bash", P(repo["setup"]), wt]);
        if r.returncode != 0: raise RuntimeError("worktree setup failed: " + (r.stderr or r.stdout)[-300:])
    return wt, branch
def commits_ahead(wt, base):
    if DRY: return 1
    r = git(wt, "rev-list", "--count", f"origin/{base}..HEAD")
    return int(r.stdout.strip() or 0) if r.returncode == 0 else 0
def _amended_only(wt, remote):
    """True when every commit only on the remote has an amended counterpart in HEAD (same author email and author date):
    the agent rewrote the runner's own pushed commits, nobody else pushed (rev-bq-03 bq3-004)."""
    fmt = ["--format=%ae %ad", "--date=raw"]
    theirs = git(wt, "log", *fmt, f"HEAD..{remote}"); mine = git(wt, "log", *fmt, f"{remote}..HEAD")
    if theirs.returncode or mine.returncode: return False
    t = [x for x in theirs.stdout.splitlines() if x.strip()]; m = set(x for x in mine.stdout.splitlines() if x.strip())
    return bool(t) and all(x in m for x in t)
def push(it, wt, branch):
    if DRY: return True
    id = it["id"]
    # audit 2026-12-09: a fix agent amended an already-pushed commit, so the push was refused (never force-push).
    # Keep the agent's final commit TREE as one new commit on top of what GitHub has; nothing on the remote is rewritten.
    # rev-bq-03 bq3-004: only when the remote tip is the runner's own last push (or holds only commits the agent amended),
    # built with commit-tree (no index, no hooks, staged files never leak in), and never report success on a failed step.
    if sh(["git", "-C", wt, "fetch", "-q", "origin", branch]).returncode == 0 and \
       sh(["git", "-C", wt, "merge-base", "--is-ancestor", f"origin/{branch}", "HEAD"]).returncode != 0:
        remote = git(wt, "rev-parse", f"origin/{branch}").stdout.strip()
        mine = sget(id, "pushed-sha")
        if not ((mine and remote == mine) or (not mine and _amended_only(wt, f"origin/{branch}"))):
            log(f"{id}: push refused: origin/{branch} ({remote[:8]}) has commits the runner did not push and the worktree is not based on them; "
                "needs a hand merge (nothing was rewritten)")
            return False
        # queue-09 (T3 t232): the re-commit is only for an agent that rewrote its own commits in THIS run, i.e. this run started
        # (or last pushed) from a commit that holds the remote tip. A worktree that started on a tree older than origin (the
        # 11 Dec incident: 31c443d under T3's merge 1632c71) is stale, not rewritten: re-committing it would undo origin's work.
        start = sget(id, "run-base") or ""; head = git(wt, "rev-parse", "HEAD").stdout.strip()
        if not (re.fullmatch(r"[0-9a-f]{40}", start) and git(wt, "merge-base", "--is-ancestor", remote, start).returncode == 0):
            log(f"{id}: push refused: the worktree HEAD ({head[:8]}) is not a descendant of origin/{branch} ({remote[:8]}) and this run "
                f"did not start from it (run base {start[:8] or 'not recorded'}): a stale tree, not the agent's own rewrite; nothing "
                "was re-committed or pushed (queue-09)")
            return False
        tree = git(wt, "rev-parse", "HEAD^{tree}").stdout.strip()
        msg = git(wt, "log", "-1", "--format=%B", "HEAD").stdout
        a = git(wt, "log", "-1", "--format=%an%x00%ae%x00%ad", "--date=raw", "HEAD").stdout.strip().split("\x00")
        env = dict(os.environ, GIT_AUTHOR_NAME=a[0], GIT_AUTHOR_EMAIL=a[1], GIT_AUTHOR_DATE=a[2]) if len(a) == 3 else None
        ctc = ["git", "-C", wt, "commit-tree", tree, "-p", remote, "-F", "-"]
        if in_agent_root(wt): ct = subprocess.run(agent_git_cmd(ctc[1:], env={k: v for k, v in (env or {}).items() if k.startswith("GIT_")}), cwd="/", input=msg, text=True, capture_output=True)
        else: ct = subprocess.run(ctc, input=msg, text=True, capture_output=True, env=env)
        new = ct.stdout.strip()
        if ct.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", new):
            log(f"{id}: push repair failed (commit-tree rc={ct.returncode}: {ct.stderr.strip()[:200]}); nothing pushed"); return False
        old = git(wt, "rev-parse", "HEAD").stdout.strip()
        if git(wt, "reset", "-q", "--soft", new).returncode != 0:
            git(wt, "reset", "-q", "--soft", old); log(f"{id}: push repair could not move HEAD; restored {old[:8]}; nothing pushed"); return False
        log(f"{id}: the agent rewrote its own commits in this run (it started from {start[:8]}, which holds origin/{branch} {remote[:8]}); "
            f"its final tree was re-committed as {new[:8]} on top of origin/{branch} (no force-push; was {old[:8]})")
    # queue-30 (BLOOM CI load): a push that only merges the trunk waits while a full run is in progress on the PR head (task 4),
    # and a PR that carries a full-CI request has it withdrawn before a new head goes out (one full run per reviewed head)
    sdel(id, "merge-main-held")
    try:
        held = merge_main_hold(it, wt, branch, base_of(it)) if it.get("repo") in REPOS else None
        if held: log(f"{id}: {held}"); sset(id, "merge-main-held", held); return False
        if git(wt, "rev-list", "--count", f"origin/{branch}..HEAD").stdout.strip() not in ("", "0"): ci_withdraw_before_push(id, it)
    except Exception as e: log(f"{id}: CI-load check before the push failed (pushing anyway): {type(e).__name__}: {str(e)[:150]}")
    if token_cfg()["on"] and in_agent_root(wt):   # queue-28 (Q8 A): bark-agent holds only the read-only token, so the runner pushes
        tip = bundle_push(it, wt, branch)
        if not tip: return False
        agent_track(wt, branch)
        sset(id, "pushed-sha", tip)
    else:
        r = sh(["git", "-C", wt, "push", "-u", "origin", branch])
        if r.returncode != 0: log(f"{id}: push failed: {r.stderr.strip()[:300]}"); return False
        sset(id, "pushed-sha", git(wt, "rev-parse", "HEAD").stdout.strip())
    sset(id, "run-base", sget(id, "pushed-sha"))   # queue-09: the next session of this run continues from this push
    return True

# ---------- prompts ----------
def tpl(name, **kw):
    s = open(P("templates", name), encoding="utf-8").read()
    for k, v in kw.items(): s = s.replace("{" + k + "}", str(v))
    return s
def build_prompts(it, base, wt, branch, runner):
    item_prompt = raw_prompt = open(os.path.join(PROMPTS, it["prompt_file"]), encoding="utf-8").read()
    if bloom_imported() and it["repo"] == "BLOOM" and SETTINGS.get("recon_closed"):   # t226: items written for bark-recon now run in BLOOM
        item_prompt = ("Runner note (t226): BLOOM main is the single trunk; bark-recon was imported into it (99f9e652) and takes no new work. "
                       "Where the task text below says bark-recon or frontier/round3b-2026-12, read BLOOM and main: same tree, same gates (npm run check).\n\n" + item_prompt)
    if bloom_imported() and it["repo"] == "BLOOM" and kind_of(it) != "research":
        # import-04 F2 review: most BLOOM prompt files still name docs(<id>) in their own text; gate 11 rejects it on BLOOM main
        # and a fix round may not rewrite a commit, so the runner's subject is stated first and wins over the task text.
        subj = it['commit_subject'].replace('<id>', it['id'])
        if GATE11_SUBJECT_RE.match(it["commit_subject"]):
            item_prompt = (f"Runner note: commit subject `{subj}` (replace <summary>) overrides "
                           "any commit subject the task text below names, such as docs(...): BLOOM main runs bark-recon's gate 11 since "
                           "the import, and it rejects every other subject.\n\n" + item_prompt)
        else:   # the row's own subject would fail gate 11 too: never tell the implementer to use it as if it were right
            item_prompt = (f"Runner note: this row's commit subject `{subj}` fails gate 11, which BLOOM main runs since the import. "
                           "It needs T3 to set a fix(review-<id>), review(<id>) or ci(<id>) subject on the queue row; "
                           "report this in your final answer.\n\n" + item_prompt)
    imp = item_implicit_areas(it)   # queue-49: above the subject and t226 notes, below the queue-31 notes (those stay first)
    if imp: item_prompt = implicit_areas_note(it, imp) + "\n\n" + item_prompt
    frags = item_fragments(it) if kind_of(it) != "research" else []
    notes = fragment_prompt_notes(it, raw_prompt, frags, base)
    if notes: item_prompt = "\n".join(notes) + "\n\n" + item_prompt   # queue-31: first, so it wins over "add a row to <shared>"
    kw = dict(id=it["id"], repo=it["repo"], base=base, areas=scope_areas(it) if frags else it["areas"], subject=it["commit_subject"].replace("<id>", it["id"]),
              wt=wt, branch=branch, title=it["title"], model=runner["key"], check=REPOS[it["repo"]].get("check", "see CLAUDE.md / AGENTS.md"))
    kw["reportdir"] = report_dir()
    kw["baseline"] = tb_cfg()["root"]   # queue-10: review.md point 4 reads <baseline>/<repo>/<sha>/ when its `done` exists
    review = tpl("review.md", **kw)
    if frags: review += "\n\n" + "\n".join(fragment_review_notes(base, frags))
    vnote = "\n\n" + vc_agent_note(it, wt) if kind_of(it) != "research" and vc_applies(it, wt) else ""   # queue-51: runner line, no template edit
    cnote = ("\n\nRunner note (codex): run targeted package tests and npm run typecheck (plus node scripts/secret-scan.mjs --check before committing); "
             "do NOT run the full 15-minute npm run check during implement/fix — CI and the runner verified cache run the full suite after push.") if runner.get("runner") == "codex" and kind_of(it) != "research" else ""
    return (item_prompt, tpl("implement.md", **kw) + vnote + cnote, review, tpl("fix.md", **dict(kw, areas=fix_areas(it, frags, kw["areas"]))) + vnote + cnote,
            tpl("research.md", **kw))
# queue-49 (T3 t319): the generator commands that write a repo's implicit areas, for the prompt note
IMPLICIT_AREAS_HOW = {"BLOOM": "`node scripts/index.mjs`, `node scripts/counts.mjs`"}
def implicit_areas_note(it, paths):
    """queue-49: the one runner note the implement, fix and review prompts carry (in the item prompt) for an item whose repo has
    implicit areas: gate 11 allows these generated paths for the item, but only as unedited generator output in a commit of its own."""
    how = IMPLICIT_AREAS_HOW.get(it.get("repo")) or "the repo's own generator scripts"
    return (f"Runner note (queue-49): besides the areas named for this item, gate 11 allows these generated paths: {', '.join(paths)}. "
            f"They are in scope only as unedited generator output ({how}), committed in their own commit with nothing else in it; "
            "run the generator only when the repo's checks ask for regenerated output. Never edit them by hand. The reviewer treats any "
            "hand edit to them, or any change to them the generator would not make, as blocking.")
AREAS_NEEDED_RE = re.compile(r"^[ \t>*`-]*AREAS-NEEDED[ \t]+(\S+)[ \t]+(\S+)[ \t]*(.*?)[ \t`]*$", re.M)
def areas_needed_note(id, text, limit=300):
    """queue-49: the no-changes note for an implement run that stopped early with `AREAS-NEEDED <id> <path> <reason>` lines
    (templates v2): 'areas needed: <path> (<reason>); ...', at most `limit` characters. Only lines for this item's id count;
    "" when there is none. The note only reports: the runner never widens an item's areas from these lines (queue-55 widens
    them only for a review's test-file `DECISION widen-areas` lines, auto_test_areas)."""
    parts = []
    for rid, path, reason in AREAS_NEEDED_RE.findall(text or ""):
        if rid.strip("`") != id: continue
        path = path.strip("`"); reason = " ".join(reason.split())
        part = f"{path} ({reason})" if reason else path
        if part not in parts: parts.append(part)
    if not parts: return ""
    note = scrub("areas needed: " + "; ".join(parts))
    return note if len(note) <= limit else note[:limit - 3].rstrip() + "..."
def fix_areas(it, frags, areas):
    """queue-31 review round 2: an open PR may already have changed a mapped shared file it declares (before the mapping went
    live). Its review flags that as must-fix, so the fix prompt keeps the declared shared file in scope, only to undo that change."""
    declared = {a[2:] if a.startswith("./") else a for a in declared_areas(it)}
    keep = [s for s, _f, _m in frags if s in declared and s not in areas.split(",")]
    return ",".join([areas] + keep) if keep else areas
def fragment_line(it, shared, frag, m, base="main"):
    fid = fragment_id(it) or it["id"]
    how = (m.get("how") or "").replace("{id}", fid).strip()
    own = "" if fid == it["id"] else f" (the fragment of the branch this row continues, not one named {it['id']})"
    return (f"Runner note (queue-31): {m.get('what') or 'Rows'} for {shared} go into {frag}{own} only" + (f" ({how})" if how else "")
            + f"; never edit {shared}, except to undo this PR's own earlier change to it "
            f"(`git checkout origin/{base} -- {shared}`, in a new commit, with those rows moved into {frag}).")
def fragment_prompt_notes(it, prompt_text, frags, base="main"):
    """queue-31: one line per active fragment mapping whose shared file the item's declared areas name, or (on that repo) whose
    path or file name the item's prompt mentions. The implement and fix prompts carry it before the task text, so a prompt that
    says "add a row to docs/audit/protected-changes.md" writes the item's own fragment instead. The one exception (review round
    2): a fix round may restore the shared file to the trunk's copy, which the review's must-fix line asks for."""
    declared = {a[2:] if a.startswith("./") else a for a in declared_areas(it)}
    return [fragment_line(it, s, f, m, base) for s, f, m in frags
            if s in declared or s in (prompt_text or "") or os.path.basename(s) in (prompt_text or "")]
def fragment_review_notes(base, frags):
    """queue-31: the review prompt line for each active mapping of the item's repo: a PR that still changes the shared file is a
    must-fix finding (count it in blocking); the rows belong in the item's own fragment."""
    return [f"Runner note (queue-31): {s} is frozen history on this repo; {m.get('what') or 'Rows'} go into one fragment per item. "
            f"If `git diff origin/{base}...HEAD` changes {s}, that is a must-fix finding (count it in blocking): move the change "
            f"into {f} in a new commit, so the PR no longer changes {s}." for s, f, m in frags]

REVIEW_RE = re.compile(r"REVIEW\s+\S+\s+blocking=(\d+)\s+residual-high=(\d+)(?:\s+owner-decision=(\d+))?")
def parse_review(text):
    m = REVIEW_RE.findall(text or "")
    return (int(m[-1][0]), int(m[-1][1]), int(m[-1][2] or 0)) if m else None

# ---------- per-run effort (queue-21; owner 8 Dec 10:30 high by default, 9 Dec late Q5 A xhigh for CRITICAL and the last day) ----------
# The claude wrapper (~/.local/bin/claude, copy hooks/claude-wrapper.sh) runs --effort xhigh/max as high unless the runner granted
# xhigh to that very agent run. A grant is two halves:
#  - a file named after the run's Claude session id in EFFORT_GRANT_DIR: `xhigh <until epoch> <item> <sha256 of a nonce>`, owned by
#    the runner's user, in a folder only that user can write (0711, so nobody else can list it);
#  - the nonce itself, a fresh random value per agent call, written once to the agent's stdin. The wrapper reads that one line
#    before it starts Claude, so neither Claude nor anything the agent starts sees it, and it is in no argv, environment or file.
# An agent cannot write a grant (it runs as bark-agent, or under deny rules), the wrapper reads no environment variable for it, and
# a session id read from `ps` or `systemctl show` is not enough without the nonce: an agent can raise neither its own effort nor
# use another run's grant. The grant is removed when the call ends and expires by itself after the agent timeout.
EFFORT_GRANT_DIR_LIVE = "/srv/bark-queue/effort-grants"
SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
def effort_grant_dir():
    return EFFORT_GRANT_DIR_LIVE if os.path.realpath(HOME) == "/home/bark/code/bark-queue" else P("state", "effort-grants")
def write_effort_grant(sid, id, effort="xhigh"):
    """Grant `effort` to the Claude session `sid` (one agent call). Returns (grant path, nonce for the agent's stdin), or
    (None, None) when the session id is not a uuid or the folder is not usable (the run then stays at high)."""
    import hashlib, secrets
    if not sid or not SID_RE.match(str(sid)): return None, None
    d = effort_grant_dir()
    try:
        os.makedirs(d, mode=0o711, exist_ok=True)
        if os.path.islink(d) or os.lstat(d).st_uid != os.getuid(): raise RuntimeError(f"{d} is not a folder owned by the runner")
        os.chmod(d, 0o711)
        until = int(time.time() + SETTINGS["agent_timeout_min"] * 60 + 600)
        nonce = secrets.token_hex(16)
        path = os.path.join(d, sid); tmp = path + ".tmp"
        with open(tmp, "w") as f: f.write(f"{effort} {until} {id} {hashlib.sha256(nonce.encode()).hexdigest()}\n")
        os.chmod(tmp, 0o644); os.replace(tmp, path)
        return path, nonce
    except Exception as e:
        log(f"{id}: effort grant not written ({str(e)[:120]}); this run stays at high"); return None, None
def drop_effort_grant(path):
    if path:
        try: os.remove(path)
        except FileNotFoundError: pass
        except Exception as e: log(f"effort grant {os.path.basename(path)[:8]} not removed: {str(e)[:100]}")
def sweep_effort_grants(now=None):
    """Remove expired grants (a runner killed mid-run leaves its grant behind until it expires). Returns how many were removed."""
    d = effort_grant_dir(); now = now or time.time(); n = 0
    try: names = os.listdir(d)
    except Exception: return 0
    for name in names:
        p = os.path.join(d, name)
        try: until = int(open(p).read().split()[1])
        except Exception: until = 0
        if until <= now:
            try: os.remove(p); n += 1
            except Exception: pass
    return n

def run_research(it, base, wt, runner, item_prompt, research_t, resume):
    """Research/audit item: the model writes a Markdown report under reports/<date>/; nothing is committed, pushed or opened as a PR."""
    id = it["id"]; rp = report_path(id)
    setstatus(id, "researching"); log(f"{id}: research with {runner['key']} -> {rp}")
    prompt = research_t.replace("{report}", rp) + "\n\n---\n\n# ITEM PROMPT\n\n" + item_prompt
    # queue-08: the reports folder is writable by agents, and the folder of the report is the one folder a research agent is
    # given. A folder link planted there must never send an agent, or the runner, somewhere else: checked before and after the run.
    ok, text = run_agent(id, "research", runner, wt, prompt, "research", "", report=rp) if plain_under_home(rp) else (False, "")
    if not plain_under_home(rp):
        log(f"{id}: the folder of {relhome(rp)} is a symlink; nothing is read or written through it")
        setstatus(id, "failed", f"report folder {relhome(os.path.dirname(rp))} is a symlink, not a folder; remove the link and queue the item again"); return
    if os.path.islink(rp) or (os.path.lexists(rp) and not os.path.isfile(rp)):
        # queue-08: the reports folder is writable by agents. A link there must never make the runner read or write its target.
        log(f"{id}: {relhome(rp)} is not a regular file; removed (a report must be a plain file)")
        try: os.unlink(rp)
        except OSError: pass
    if report_written(rp):
        setstatus(id, "done", f"report: {rp}"); log(f"{id}: report written {rp}")
    elif ok and len(text) > 400:  # fallback: the model put the report in its final answer
        open(rp, "w").write(text); setstatus(id, "done", f"report (from final answer): {rp}")
    else:
        setstatus(id, "failed", "no report produced" + ("" if ok else f": {text[:120]}"))

# ---------- the worker ----------
# ---------- review rounds kept across restarts (queue-02, research-12 F1, owner Q2 8 Dec) ----------
# A restart used to re-run the review from round 0: paid reviews were redone, reviews/<id>.round0.md was overwritten and posted
# again, and an item could get more than max_fix_rounds fix rounds (owner 7 Dec 20:18: at most 2). state/<id>/ now keeps
#   review-round          the round the item is in (rev-bq-01 bq1-012)
#   fix-rounds            how many fix rounds were started; never lowered, kept after the item ends; the loop never goes below it
#   review-verdicts.json  each reviewer's verdict, text and review file per round, with the head it reviewed
#   fix-pending.json      the review an interrupted fix round was working from
# On resume a reviewer whose verdict is recorded for this round and this head is not run again; a review file is never overwritten.
VERDICTS_FILE = "review-verdicts.json"
def load_verdicts(id):
    try: d = json.load(open(P("state", id, VERDICTS_FILE)))
    except Exception: return {}
    return d if isinstance(d, dict) else {}
def save_verdict(id, rnd, sha, ri, entry):
    """Record reviewer ri's result for round rnd at head sha (written whole and renamed, so a kill leaves the old file or the new)."""
    with LOCK:
        d = load_verdicts(id)
        r = d.get(str(rnd))
        if not isinstance(r, dict) or r.get("sha") != sha: r = {"sha": sha, "reviewers": {}}
        r.setdefault("reviewers", {})[str(ri)] = entry; d[str(rnd)] = r
        tmp = os.path.join(sdir(id), VERDICTS_FILE + ".tmp")
        with open(tmp, "w") as f: json.dump(d, f)
        os.replace(tmp, P("state", id, VERDICTS_FILE))
def saved_review(id, rnd, sha, ri, key):
    """Reviewer ri's recorded result for round rnd, if it reviewed this exact commit with the same reviewer; else None. A dirty
    or unknown head never matches, so such a review runs again."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""): return None
    r = load_verdicts(id).get(str(rnd))
    if not isinstance(r, dict) or r.get("sha") != sha: return None
    e = (r.get("reviewers") or {}).get(str(ri))
    if not isinstance(e, dict) or e.get("key") != key: return None
    v = e.get("verdict")
    if not (isinstance(v, list) and len(v) == 3 and all(type(x) is int and x >= 0 for x in v)): return None
    return e
def new_review_file(id, rnd, ri):
    """The first free name among reviews/<id>.roundN[.rK].md, then .run2.md, .run3.md, ...: an existing review is never overwritten."""
    base = f"{id}.round{rnd}" + ("" if ri == 0 else f".r{ri+1}")
    p = P("reviews", base + ".md"); n = 2
    while os.path.lexists(p): p = P("reviews", f"{base}.run{n}.md"); n += 1
    return p
FIX_BATCH_NOTE = ("Batched fix round (queue-30, BLOOM CI load): this one round addresses every blocking and high finding of every reviewer "
                  "of this review round below, all in one push; there is no separate round per reviewer, and every push costs a CI run. Do not "
                  "merge the trunk into the branch unless the PR is conflicting.")

# ---------- prior round context for re-reviews (queue-58, T3 audit, 16 Dec 2026) ----------
# Each review round used to start cold. It never saw what the round before it had found, so rounds kept raising new findings
# before anyone confirmed the old ones were fixed (exec-aud006-consent-mandatory: 6 rounds, 564 minutes; reviews were 53% of
# that day's model spend). From round 1 on, the reviewer prompt ends with a PRIOR ROUND section (prior_round_note):
#  - the blocking and high findings of round N-1, for every reviewer, cut from its review file reviews/<id>.round<N-1>*.md
#    (its findings section only; PRIOR_CAP characters at most, all reviewers together);
#  - the commit round N-1 reviewed, and the command `git diff <that sha>..HEAD`.
# The reviewer first says for each such finding whether it is fixed at HEAD, then reviews the whole PR diff as before. Context
# only: model, effort, template, scope, severity rules and verdict line are unchanged, and the section never narrows the review
# to the delta. Round 0 gets no section, so its prompt stays byte-identical to the one before. A later round gets none when no
# review file of the round before can be read, when settings rereview_prior is anything but true, or when building it fails
# (logged); its prompt is then the one of before as well. Howto: docs/howto.d/queue-58-rereview-prior-findings.md.
PRIOR_CAP = 6000   # characters of quoted findings in one PRIOR ROUND section, all reviewers together (T3's cap)
PRIOR_HEADING_RE = re.compile(r"[ \t]{0,3}(#{1,6})(?!#)(?:[ \t]+(.*?))?[ \t#]*$")   # a markdown heading: its level and its title
PRIOR_FENCE_RE = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})")   # a code fence line; the lines up to its closing fence are code
PRIOR_TITLE_RE = re.compile(r"[\W_]*(?:\d+[.)]?[\W_]*)?findings\b", re.I)   # Findings, **Findings**, 2. Findings (fixable ...)
PRIOR_VERDICT_RE = re.compile(r"[ \t>*`]*REVIEW[ \t]+\S+[ \t]+blocking=")   # the verdict line ends a review's findings
PRIOR_CELL_RE = re.compile(r"(?<!\\)\|")   # a table cell border (an escaped \| is cell text)
PRIOR_DROP = {"nit", "nits", "low", "info", "note", "notes", "none", "fyi", "n/a", "pre-existing", "-", "–", "—"}   # never counted
def prior_review_files(id, rnd):
    """[(reviewer index, path)]: the review file of each reviewer of review round rnd, in reviewer order. While the item runs,
    the round's verdict record names them (review-verdicts.json, written after each file); only that run's reviewers count.
    Without a record (an item run again after it ended) it is the newest run of each reviewer's file, as new_review_file names
    them: <id>.round<rnd>.md for reviewer 1, .r2.md for reviewer 2, then .run2.md, .run3.md and so on. When the record's files
    are gone, the result is []: an older run's review never stands in."""
    num = r"([2-9]|[1-9][0-9]+)"
    rx = re.compile(re.escape(id) + rf"\.round{int(rnd)}(?:\.r{num})?(?:\.run{num})?\.md")
    rec = load_verdicts(id).get(str(rnd))
    revs = rec.get("reviewers") if isinstance(rec, dict) else None
    names = {}
    if isinstance(revs, dict) and revs:
        for k, e in revs.items():
            m = rx.fullmatch(os.path.basename(str(e.get("file") or ""))) if isinstance(e, dict) else None
            if m and re.fullmatch(r"[0-9]+", str(k)) and int(m.group(1) or 1) == int(k) + 1: names[int(k)] = m.group(0)
    else:
        try: listing = os.listdir(REVIEWS)
        except OSError: listing = []
        runs = {}
        for name in listing:
            m = rx.fullmatch(name)
            if not m: continue
            ri, run = int(m.group(1) or 1) - 1, int(m.group(2) or 1)
            if run > runs.get(ri, (0, ""))[0]: runs[ri] = (run, name)
        names = {ri: name for ri, (_run, name) in runs.items()}
    return [(ri, P("reviews", names[ri])) for ri in sorted(names)]
def prior_round_sha(id, rnd, wt):
    """The commit review round rnd reviewed, from its verdict record, when it is a plain commit id that git can name in the
    worktree; else "" (no record, a dirty head, or a commit the worktree does not have): then there is no delta command."""
    rec = load_verdicts(id).get(str(rnd))
    sha = rec.get("sha") if isinstance(rec, dict) else None
    if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)): return ""
    return sha if git(wt, "cat-file", "-e", sha + "^{commit}").returncode == 0 else ""
def prior_read(path, limit=1 << 20):
    """A review file's text (at most limit characters), or None when the path is not a plain file (a link, a folder)."""
    if os.path.islink(path) or not os.path.isfile(path): return None
    with open(path, encoding="utf-8", errors="replace") as f: return f.read(limit)
def prior_fenced(lines):
    """For each line, True when it opens or closes a code fence, or lies inside one (so it is no heading and no table row). A fence
    closes on a line of its own character, at least as long. A backtick opener with another backtick after it is inline code,
    not a fence. An unclosed fence runs to the end, as in CommonMark."""
    out, fence = [], ""
    for line in lines:
        s = line.strip()
        if fence:
            if s and set(s) == {fence[0]} and len(s) >= len(fence): fence = ""
            out.append(True); continue
        m = PRIOR_FENCE_RE.match(line)
        if m and not (m.group(1)[0] == "`" and "`" in line[m.end():]): fence = m.group(1)
        out.append(bool(fence))
    return out
def prior_cells(line):
    """The trimmed cells of a markdown table row."""
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip() for c in PRIOR_CELL_RE.split(s)]
def prior_delim(line):
    """True for the delimiter row under a table header (| --- | :-: |): only dashes and colons between the cell borders."""
    return "|" in line and all(re.fullmatch(r":?-+:?", c) for c in prior_cells(line))
def prior_dropped(cell):
    """True for a severity that never counts: its first word is nit, low, info, note, none and the like, and it names no
    blocking or high. So `low (blocking)` stays, and `medium (not blocking)` stays too (it may be residual-high)."""
    s = re.sub(r"[*_`]", "", cell).strip().lower()
    if re.search(r"\b(?:blocking|high)\b", re.sub(r"\b(?:not|non)[ -]+(?:blocking|high)\b", "", s)): return False
    return re.split(r"[^a-z/–—-]", s, 1)[0] in PRIOR_DROP
def prior_rows(lines, fenced, tables_only=False):
    """(every line, filtered lines, rows kept, rows dropped) of one part of a review. A table is a header row with a delimiter
    row under it; it ends at the first line without a cell border. The filtered lines leave out the rows that prior_dropped names
    in each table with a severity column, and such a table once no row is left. tables_only: only the tables with a severity
    column, each followed by a blank line."""
    full, filt, kept, dropped, i = [], [], 0, 0, 0
    while i < len(lines):
        if not fenced[i] and "|" in lines[i] and i + 1 < len(lines) and not fenced[i + 1] and prior_delim(lines[i + 1]):
            col = next((k for k, c in enumerate(prior_cells(lines[i])) if "severity" in re.sub(r"[*_`]", "", c).lower()), None)
            j = i + 2
            while j < len(lines) and not fenced[j] and "|" in lines[j]: j += 1
            if col is not None or not tables_only:
                rows = lines[i + 2:j]
                keep = rows if col is None else [r for r in rows if not prior_dropped((prior_cells(r) + [""] * col)[col])]
                if col is not None: kept += len(keep); dropped += len(rows) - len(keep)
                tail = [""] if tables_only else []
                full += lines[i:j] + tail
                if keep: filt += lines[i:i + 2] + keep + tail
            i = j; continue
        if not tables_only: full.append(lines[i]); filt.append(lines[i])
        i += 1
    return full, filt, kept, dropped
def prior_findings(text):
    """(findings, where they come from, verdict) of one review, its runner header removed. The findings are the review's first
    findings section, which ends at the next heading of the same or a higher level, or at the verdict line. A review with no such heading
    gives its tables with a severity column, and one with neither gives its whole text (none, when its verdict is clean). Rows
    rated nit, low or info are left out only when the rows kept still number at least the larger of the review's blocking and
    residual-high counts. Some reviews rate a counted finding low; such a review keeps every row."""
    v = parse_review(text)
    lines = text.split("\n"); fenced = prior_fenced(lines)
    start = end = level = None
    for i, line in enumerate(lines):
        if fenced[i]: continue
        h = PRIOR_HEADING_RE.match(line)
        if start is None:
            if h and h.group(2) and PRIOR_TITLE_RE.match(h.group(2)): start, level = i + 1, len(h.group(1))
        elif (h and len(h.group(1)) <= level) or PRIOR_VERDICT_RE.match(line): end = i; break
    need = max(v[0], v[1]) if v else None   # each counted finding has its own row, or one row counts in both
    if start is not None:
        full, filt, kept, dropped = prior_rows(lines[start:end], fenced[start:end]); where = "its findings section"
    else:
        full, filt, kept, dropped = prior_rows(lines, fenced, tables_only=True); where = "its tables with a severity column"
        if not full:
            if need == 0: return "", "", v
            full = filt = [l for k, l in enumerate(lines) if fenced[k] or not PRIOR_VERDICT_RE.match(l)]
            where = "the whole review (it has no findings section or severity table)"
    out = full
    if need is not None and kept >= need:
        out = filt
        if dropped: where += f"; {dropped} nit, low or info " + ("row is" if dropped == 1 else "rows are") + " left out"
    return "\n".join(out).strip(), where, v
def prior_block(prev, ri, path, text):
    """One reviewer's part of the PRIOR ROUND section: a heading with its verdict counts, the file it comes from, and its
    findings with every line quoted (after the secret-shape scrub), so no line of a review can pass for a runner instruction."""
    if text.startswith("**Fresh-session review"): text = text.split("\n\n", 1)[1] if "\n\n" in text else ""   # the runner's header
    body, where, v = prior_findings(text)
    head = f"## Round {prev}, reviewer {ri + 1}: " + (f"blocking={v[0]} residual-high={v[1]} owner-decision={v[2]}" if v else "no verdict line")
    if not body: return f"{head}\n\nFrom `{path}`: " + ("no blocking or high finding." if v else "the review is empty.")
    return f"{head}\n\nFrom `{path}`, {where}:\n\n" + "\n".join(("> " + l).rstrip() for l in scrub(body).split("\n"))
def prior_cut(text, n, path, cap):
    """text in at most n characters. A longer text ends where a note naming the file with the rest still fits: at the last line
    end when less than 200 characters of an unfinished line follow it (a stub such as `| **blocking**` says nothing), else at
    the last space. The note goes on that same line. So a cut splits no token, and the note's punctuation joins the cut line:
    the cut makes no new secret shape in text that was scrubbed whole before."""
    if len(text) <= n: return text
    note = f" [cut at the {cap}-character cap; the rest is in {path}]"
    if n <= len(note): return text[:n]   # a share too small to hold the note (a cap far below PRIOR_CAP)
    head = text[:n - len(note)]
    nl = len(head) if text[len(head)] == "\n" else head.rfind("\n")   # the room may end right at a line end
    k = nl if 0 < nl and len(head) - nl <= 200 else max(head.rfind(" "), nl)
    return (head[:k] if k > 0 else head).rstrip() + note
def prior_fit(blocks, cap):
    """The reviewers' blocks [(text, path)], joined by blank lines into at most cap characters. Each block gets an equal share;
    a block that needs less leaves the rest to the longer ones, and a block longer than its share is cut (prior_cut)."""
    sep = "\n\n"; room = cap - len(sep) * (len(blocks) - 1); share = {}
    for n, k in enumerate(sorted(range(len(blocks)), key=lambda k: len(blocks[k][0]))):
        share[k] = min(len(blocks[k][0]), max(room, 0) // (len(blocks) - n)); room -= share[k]
    out = sep.join(prior_cut(text, share[k], path, cap) for k, (text, path) in enumerate(blocks))
    return out if len(out) <= cap else out[:cap]   # only a cap smaller than the blank lines between the blocks gets here
def prior_section(rnd, sha, head, base, findings, cap):
    """The PRIOR ROUND text for the reviewer prompt of round rnd: what the reviewer does with it, then the findings."""
    prev = rnd - 1
    if sha: delta = (f"Round {prev} reviewed commit `{sha}`. To see what changed since then, run `git diff {sha}..HEAD`."
                     + (" HEAD is still that commit: nothing was committed after that review." if head == sha else ""))
    else: delta = f"The runner has no commit of round {prev} that git can name here, so this section gives no delta command."
    return (f"\n\n---\n\n# PRIOR ROUND (review round {prev})\n\n"
            f"Runner note (queue-58): this is review round {rnd}. {delta}\n\n"
            "Do these two things, in this order:\n"
            "1. Start your review with a `## Prior round` section: for each finding quoted below, say whether it is fixed at HEAD "
            "(fixed, not fixed, or not a defect after all), with the evidence (`file:line`, a test or a command).\n"
            f"2. Then review the whole PR diff, `git diff origin/{base}...HEAD`, exactly as the review instructions above say. The delta "
            "command is a pointer, never a limit. Scope, the severity rules, the files you review and the verdict line all stay the same. "
            "A prior finding that is still open at HEAD is a finding of this round too, under the same rules.\n\n"
            f"Each quote below comes from that reviewer's review file; together the quotes hold at most {cap} characters.\n\n" + findings)
def prior_round_note(it, rnd, head, wt, base, cap=PRIOR_CAP):
    """queue-58: the PRIOR ROUND section for the reviewer prompt of review round rnd at head, appended after the item prompt.
    "" for round 0, with the switch off, when no review file of round rnd-1 can be read, and on any error (logged): the prompt
    is then exactly the one of before."""
    if rnd < 1 or SETTINGS.get("rereview_prior", True) is not True: return ""
    id = it["id"]; prev = rnd - 1
    try:
        blocks = []
        for ri, path in prior_review_files(id, prev):
            try: text = prior_read(path)
            except OSError: text = None
            if text is not None: blocks.append((prior_block(prev, ri, path, text), path))
        if not blocks:
            log(f"{id}: queue-58: no readable review file of round {prev}, so review round {rnd} runs without a PRIOR ROUND section"); return ""
        sha = prior_round_sha(id, prev, wt)
        tail = f"the delta from {sha[:12]}" if sha else "no delta command (git names no commit of that round)"
        log(f"{id}: queue-58: review round {rnd} gets a PRIOR ROUND section from {len(blocks)} review file(s) and {tail}")
        return prior_section(rnd, sha, head, base, prior_fit(blocks, cap), cap)
    except Exception as e:
        log(f"{id}: queue-58: review round {rnd} runs without its PRIOR ROUND section ({type(e).__name__}: {str(e)[:160]})"); return ""

# ---------- owner-decision shortcut, tests only (queue-55, T3 16 Dec 2026 13:40 under Charlie's delegation) ----------
# BLOOM #308 stopped at blocking=0 owner-decision=1 only because the item's own test file was outside its areas; T3 then widened
# the row and queued a continuation by hand. That answer never changes (Charlie: never trade quality for speed, add the test), so
# the runner gives it now. When every owner item of a review round is a `DECISION widen-areas` line naming test files of the
# item's own package, the paths join the item's areas in queue.tsv (backup first; one line in logs/runner.log and in
# state/<id>/auto-decision), the commit-scope areas are republished as after any queue.tsv change (sync_md), and the fix round of
# that review adds the tests on the same PR. The fix-round cap, a clean fresh review of the new head and CI still decide the label.
# Everything else keeps today's stop (needs-owner-decision): another DECISION kind, an owner item without its DECISION line, a
# widen line that names more than its path list (decision_paths), a test path of another package or under docs/, scripts/ or
# .github/, a P4 money path or item, no fix round left, a reviewed head git cannot name, a new path the scheduler's overlap
# rule holds (an open PR, a running item or a manual claim has it, or the open-PR list is unknown: auto_test_overlap), and a
# queue.tsv row the runner cannot read or rewrite exactly. Off switch: settings auto_test_areas = false (only JSON true, or no
# key at all, keeps it on).
AUTO_TEST_PATH_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)+")   # no dot folder, glob, comma, tab or space
AUTO_TEST_SHAPES = (re.compile(r"tests/test_[A-Za-z0-9_]+\.py"),               # tests/test_*.py, in the repo's tests/ folder
                    re.compile(r"[^/]+/[^/]+/test/[^/]+\.test\.(?:ts|mjs)"))   # <a>/<b>/test/*.test.ts (so *.synthetic.test.ts), *.test.mjs
AUTO_TEST_DENY = ("docs", "scripts", ".github")   # folders the runner never widens to, test-shaped files included
DECISION_LINE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d{1,3}[.)])[ \t]+)?((?:\*\*|__|`)*)[ \t]*DECISION\b(.*)$", re.M)
DECISION_KIND_RE = re.compile(r"[ \t]+([A-Za-z][A-Za-z-]*)(.*)$")
DECISION_END_RE = re.compile(r"\s[-–—](?=\s|$)|:(?=\s|$)|\s\(|;|\*\*")   # where the reason starts on an unmarked line
DECISION_WORD_RE = re.compile(r"[\w./-]+")   # the words of a reason (decision_paths); every other character separates them
DECISION_PATHISH_RE = re.compile(r"/|\.[A-Za-z][A-Za-z0-9]+$")   # a word that may be a path: a / or a file extension (HOWTO.md)
DECISION_STOP_RE = re.compile(r"[ \t>]*(?:#{1,6}(?:[ \t]|$)|REVIEW\b)")   # a heading or the verdict line ends a DECISION entry
def auto_test_on():
    """settings.auto_test_areas: on while the key is missing or exactly JSON true. Any other value (false, 0, "off", a typo)
    keeps the owner-decision stop of before."""
    return SETTINGS.get("auto_test_areas", True) is True
def auto_test_package(a):
    """The package folder of a path or area: the first two segments of the folder it is in (an area ending with / is a folder
    itself; a glob counts by its literal folder). apps/web for apps/web/test/a.test.ts and for apps/web/src/, tests for
    tests/test_x.py. "" for a file at the repo root or a malformed area, which never matches a test path."""
    a = str(a or "").strip()
    a = a[2:] if a.startswith("./") else a
    if is_glob(a): a = lit(a)[:lit(a).rfind("/") + 1]
    parts = a.split("/")[:-1]
    if not parts or any(x in ("", ".", "..") for x in parts): return ""
    return "/".join(parts[:2])
def auto_test_refusal(p, pkgs):
    """Why the runner does not add path p (named by a review's widen-areas line) to the item's areas by itself; "" when it does.
    pkgs: the package folders of the item's declared areas (auto_test_package)."""
    if len(p) > 200: return "not a plain repo-relative file path"
    deny = [s for s in p.split("/")[:-1] if s in AUTO_TEST_DENY]
    if deny: return f"under {deny[0]}/, which the runner never widens to by itself"
    if not AUTO_TEST_PATH_RE.fullmatch(p): return "not a plain repo-relative file path"
    if not any(r.fullmatch(p) for r in AUTO_TEST_SHAPES): return "not a test file (tests/test_*.py, <a>/<b>/test/*.test.ts or *.test.mjs)"
    if auto_test_package(p) not in pkgs: return f"its package {auto_test_package(p)}/ holds none of the item's areas"
    if p4_money_areas(p): return "a P4 money path (owner M10: the tests of money code count as money)"
    return ""
def decision_paths(deco, tail, more=""):
    """The path words of one `DECISION widen-areas <paths>` line, [] when none can be read. They end where the code span or bold
    mark the line opened with closes (it must close), else at the first reason separator (`: `, ` - `, ` (`, `;`, `**`).
    Commas and spaces separate paths. Backticks, quotes and a sentence's last full stop around a path are dropped.
    None when the rest of the line, or `more` (the next lines of its entry, decision_more), names DECISION again or another
    word that may be a path: one with a / or a file extension (apps/web/src/x.ts, HOWTO.md). Only these paths and their
    file names may come back there. Such a line can ask for more paths than the runner reads, so the owner stop stays
    (review round 1 of queue-55)."""
    if not tail[:1].isspace(): return []
    if deco:
        end = tail.find("`" if "`" in deco else deco[:2])
        if end < 0: return []
    else:
        m = DECISION_END_RE.search(tail); end = m.start() if m else len(tail)
    out = []
    for w in re.split(r"[\s,]+", tail[:end]):
        w = w.strip("`'\"*").rstrip(".;:")
        w = w[2:] if w.startswith("./") else w
        if w: out.append(w)
    if not out: return []
    rest = tail[end:] + "\n" + more
    if "DECISION" in rest: return None
    named = set(out) | {p.rsplit("/", 1)[-1] for p in out}
    for w in DECISION_WORD_RE.findall(rest):
        w = w.rstrip("._"); w = w[2:] if w.startswith("./") else w
        if w not in named and DECISION_PATHISH_RE.search(w): return None
    return out
def decision_more(text, pos):
    """The lines after a DECISION line (it ends at pos) that belong to its entry, for decision_paths: up to a blank line, a
    heading, the REVIEW line or the next DECISION line. After a blank line, only an indented paragraph (a list item's own)
    still belongs to it."""
    more = []; gap = False
    for line in text[pos:].split("\n")[1:]:
        if not line.strip(): gap = True; continue
        if gap and not line.startswith((" ", "\t")) or DECISION_LINE_RE.match(line) or DECISION_STOP_RE.match(line): break
        more.append(line)
    return "\n".join(more)
def review_decisions(text):
    """The DECISION lines of one review (templates/review.md, "Needs Charlie's decision") as [(kind, paths)]: one per line that
    starts with DECISION after list, quote, bold or code marks. A table row or prose does not count. kind is "?" when none can be
    read; paths is decision_paths() for a widen-areas line, with the next lines of its entry, and [] for any other kind."""
    out = []; text = text or ""
    for m in DECISION_LINE_RE.finditer(text):
        k = DECISION_KIND_RE.match(m.group(2))
        kind = k.group(1) if k else "?"
        out.append((kind, decision_paths(m.group(1), k.group(2), decision_more(text, m.end())) if kind == "widen-areas" else []))
    return out
def auto_test_decision(it, reviewed):
    """(paths, "") when the runner may decide the owner items of a review round by itself, else ([], why). reviewed holds one (verdict,
    review text) per reviewer of the round, in reviewer order. Each reviewer's owner-decision count must equal its DECISION lines,
    so an owner item written as prose keeps the stop; each line must be `widen-areas` with a path list that nothing more follows
    (decision_paths), and each path must pass auto_test_refusal against the item's declared areas. An item whose own areas are
    P4 money code never qualifies (owner M10). The paths come back once each, in the order the reviews name them."""
    if p4_money_areas(it.get("areas")): return [], "the item's own areas are P4 money code (owner 9 Dec P4 and M10): its scope stays with Charlie"
    pkgs = {auto_test_package(a) for a in declared_areas(it)} - {""}
    paths = []
    for n, (v, text) in enumerate(reviewed, 1):
        lines = review_decisions(text)
        if len(lines) != v[2]: return [], f"reviewer {n} counts {v[2]} owner item(s) but lists {len(lines)} DECISION line(s)"
        for kind, ps in lines:
            if kind != "widen-areas": return [], f"reviewer {n} lists a DECISION {kind[:40]} line"
            if ps is None: return [], f"reviewer {n} lists a DECISION widen-areas line that names another path or DECISION after its paths"
            if not ps: return [], f"reviewer {n} lists a DECISION widen-areas line with no readable path"
            for p in ps:
                why = auto_test_refusal(p, pkgs)
                if why: return [], f"reviewer {n} names {p[:120]}: {why}"
                if p not in paths: paths.append(p)
    return (paths, "") if paths else ([], "no reviewer lists a DECISION line")
def auto_test_overlap(it, add, prs):
    """Review round 0 of queue-55: the first collision of the paths the runner would add, under the scheduler's own overlap rule
    (overlap_blocks: an open PR's files, a running item's areas, a manual claim in QUEUE.md), or "" when there is none. A
    continuation row with those areas waits in item_reason for the same thing; without this check the widened item would edit
    the file next to another PR or running item. Running items are the queue.tsv rows with a live status (live_running), read
    again here; prs is the repo's open_prs() list."""
    others = {k: x for k, x in live_running(parse_tsv(QUEUE_TSV)).items() if k != it["id"]}
    return next((why for _key, why in overlap_blocks(dict(it, areas=",".join(add)), others, prs)), "")
def widen_test_areas(it, paths, ctx):
    """Adds `paths` to the item's areas in queue.tsv, with queue_row and write_rows of tsv.py. That column of that line is the
    only change: the line must be the row queue_row read, its id must be in queue.tsv once, and its areas must be the ones the
    item started with. A path an area already holds is not added again. So a restart after the write changes nothing.
    The paths it adds must pass auto_test_overlap first; an open-PR list that is unknown stops it too.
    Before the write queue.tsv is backed up (queue.tsv.bak-<time>-auto-test-areas) and read again, and it is read once more
    after it. Then sync_md() republishes the commit-scope areas, and one line goes to logs/runner.log and
    state/<id>/auto-decision. Returns (areas, line), or (None, why): queue.tsv is unchanged then, unless the read after the
    write found another change (logged; the backup stays)."""
    id = it["id"]; add = []; bak = ""; pub = ""
    try:
        # The PR list is read before the lock (gh can take a while), and only when a path would be added: the row check below
        # makes the lock's `add` the same list. A list the scheduler cannot read now is unknown state, so the stop stays.
        prs = open_prs(it["repo"]) if any(not any(file_in_area(p, a) for a in declared_areas(it)) for p in paths) else []
        if prs is None: return None, f"the open-PR list of {it['repo']} is unknown (a gh error, a timeout or no gh budget left), so the scheduler's overlap rule cannot be checked"
        with LOCK:   # one worker at a time rewrites queue.tsv in this runner
            row = queue_row(id)
            if not row: return None, "its row is in neither queue.tsv nor queue-held.tsv"
            rd = lambda: open(QUEUE_TSV, encoding="utf-8", newline="").read()   # exact bytes: no newline translation
            old = rd()
            lines = old.split("\n"); n = int(row.get("_line") or 0); ci = COLS.index("areas")
            f = lines[n - 1].split("\t") if 0 < n <= len(lines) else []
            if len(f) <= ci or f[0] != id or f[ci] != row["areas"]: return None, f"queue.tsv line {n} is not its row (a held row, or the file changed)"
            if sum(1 for x in lines if x.split("\t", 1)[0] == id) != 1: return None, "its id is in queue.tsv more than once"
            if row["areas"] != it.get("areas"): return None, "the row's areas changed since the item started"
            have = declared_areas(row)
            add = [p for p in paths if not any(file_in_area(p, a) for a in have)]
            if add:
                hit = auto_test_overlap(it, add, prs)   # under the lock, so two workers that add one path cannot both pass
                if hit: return None, f"adding {', '.join(add)[:200]} would break the scheduler's overlap rule: {hit}"
                f[ci] = f[ci] + "," + ",".join(add)
                new = "\n".join(lines[:n - 1] + ["\t".join(f)] + lines[n:])
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S"); bak = f"{QUEUE_TSV}.bak-{stamp}-auto-test-areas"; k = 1
                while os.path.lexists(bak): bak = f"{QUEUE_TSV}.bak-{stamp}-auto-test-areas~{k}"; k += 1
                shutil.copy2(QUEUE_TSV, bak)
                if open(bak, encoding="utf-8", newline="").read() != old: return None, f"the backup {relhome(bak)} does not match queue.tsv"
                if rd() != old: return None, f"queue.tsv changed while the runner rewrote it (backup {relhome(bak)})"
                write_rows(QUEUE_TSV, new)
                if rd() != new:
                    log(f"{id}: WARNING: queue.tsv changed again right after the queue-55 write (backup {relhome(bak)}); T3 checks the row")
                    return None, f"queue.tsv does not hold the new row right after the write (backup {relhome(bak)})"
            areas = f[ci]
        if add:
            try: sync_md(); pub = "commit-scope areas republished"
            except Exception as e: pub = f"commit-scope areas not republished here ({type(e).__name__}); the runner loop writes them within one poll"
        kept = [p for p in paths if p not in add]
        line = (f"queue-55 auto-decision, {ctx}: every owner item was a test-file widen-areas line; "
                + (f"added {', '.join(add)} to its areas in queue.tsv (backup {relhome(bak)}), {pub}" if add else "queue.tsv unchanged")
                + (f"; already in its areas: {', '.join(kept)}" if kept else ""))
        log(f"{id}: {line}")
        with open(os.path.join(sdir(id), "auto-decision"), "a", encoding="utf-8") as fh: fh.write(f"{now_s()}\t{scrub(line)}\n")
        return areas, line
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:160]}"
def auto_test_areas(it, rnd, rounds, head, reviewed):
    """Runs when a review round has owner items (each verdict as in auto_test_decision). Returns the test paths the runner decided:
    they are then in queue.tsv, in the commit-scope areas and in it["areas"]. Returns [] for today's stop; the reason is logged
    unless settings auto_test_areas is off. head is the reviewed commit (reviewed-sha); one that is no commit id also stops."""
    id = it["id"]
    if not auto_test_on(): return []
    paths, why = auto_test_decision(it, reviewed)
    if paths and (rnd + 1 > rounds or fix_rounds_used(id) > rnd + 1):   # the cap check of the fix round itself (_run_item)
        paths, why = [], f"no fix round left ({fix_rounds_used(id)} of {rounds} used)"
    if paths and not re.fullmatch(r"(?:dirty:)?[0-9a-f]{40}", str(head)):   # git could not name the reviewed commit: unknown state
        paths, why = [], "the reviewed head is unknown (git rev-parse gave no commit id)"
    if paths:
        areas, why = widen_test_areas(it, paths, f"review round {rnd} at {str(head)[:12]}, fix round {rnd + 1} of {rounds} adds the tests")
        if areas is not None:
            it["areas"] = areas   # the scheduler keeps this dict for the running item, so its overlap checks see the paths now
            return paths
    log(f"{id}: queue-55: review round {rnd}: the owner item(s) stay with Charlie, as before ({why})")
    return []
def auto_test_pending(it, pend):
    """For a fix round a restart interrupted (fix-pending.json): (paths, "") when it was started for the runner's decision,
    ([], "") when it was not, ([], why) when its record cannot be read or the item's areas no longer hold its paths (an edit by
    hand). The runner then stops for the owner and does not run that round."""
    a = pend.get("auto_test_areas")
    if a is None: return [], ""
    if not (isinstance(a, list) and a and all(isinstance(p, str) and AUTO_TEST_PATH_RE.fullmatch(p) for p in a)):
        return [], "the interrupted fix round's record has no readable test path"
    gone = [p for p in a if not any(file_in_area(p, x) for x in declared_areas(it))]
    return ([], f"the item's areas no longer hold {', '.join(gone)[:200]}") if gone else (a, "")
def auto_test_note(paths):
    """The runner note of the fix round that adds the tests: after FIX_BATCH_NOTE, before the review findings."""
    return (f"Runner note (queue-55, T3 16 Dec 2026): every owner item of this review asks to widen the areas to test files of this item's own package ({', '.join(paths)}). "
            "That decision is always yes. "
            "The runner has added these files to the item's areas in queue.tsv and in the commit-scope areas, so they are in scope now. "
            "This round adds those tests, with the cases the review lists for them, and fixes every blocking and high finding below as usual. "
            "Point 3 of your rules does not apply to these `DECISION widen-areas` lines: the runner has decided them, and no other owner item is open. "
            "In those files, add or extend tests only; never delete, skip or loosen an existing check.")
def run_item(it):
    id = it["id"]; back = held = None
    try:
        with pool_scope(item_pool(id)): _run_item(it)   # queue-60: every agent call of the item runs on its Claude pool (state/<id>/pool)
    except PoolPaused as e: back = str(e)   # queue-60: the row goes back to the queue (end of finally)
    except DrainRestart as e: back = str(e) or "draining for restart"   # P1: drain-restart; requeue without failing
    except SandboxRequired as e: held = str(e)   # queue-28: nothing ran as bark; the row waits in the queue (end of finally)
    except Exception as e:
        log(f"{id}: worker crashed: {e}")
        setstatus(id, "failed", f"worker error: {str(e)[:200]}")
    finally:
        if status(id) in TERMINAL:   # progress markers only matter for an unfinished run
            vc_cancel(id)   # queue-51: nobody reads a check of an item that ended (a failed push after a fix); its unit stops
            shutil.rmtree(item_tmpdir(id), ignore_errors=True)
            if not DRY and os.path.isdir(agent_tmpdir(id)) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", id):
                subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", agent_tmpdir(id)], cwd="/", capture_output=True)
            sdel(id, "review-round"); sdel(id, "fix-pending.json"); sdel(id, VERDICTS_FILE)   # fix-rounds stays: the cap is per item (queue-02)
            for f in glob.glob(P("state", id, "session-*")) + glob.glob(P("state", id, "handoff-checkfix*")):   # TCW: hand-off marks are per run
                try: os.remove(f)
                except Exception: pass
        sset(id, "end", now_s()); sync_md()
        if back:
            # queue-60: the row frees its lane and waits in the queue, as after a restart (requeue_interrupted).
            # Its session and state/<id>/pool stay; pool_pick keeps it on that pool.
            # state/<id>/parked keeps its areas from new rows (_loop_once).
            # The status goes last: the worker writes nothing after it.
            # So a new start cannot race the old worker.
            sset(id, "parked", back); log(f"{id}: back in the queue with no lane held: {back}"); sdel(id, "status")
        elif held:
            # queue-28: prepare_wt refused before it touched anything; the scheduler then holds the row by the same rule
            # (bark_run_reason in item_reason) until require_sandbox is off, or until the row can run in the sandbox.
            sset(id, "waiting", held); log(f"{id}: back in the queue, not started: {held}"); sdel(id, "status")

# ---------- Zero-Waste B2: 15-30s $0 local pre-review gate (before push & LLM review) ----------
DEFAULT_PRE_REVIEW_GATE = {"enabled": True, "step_timeout_s": 30, "total_timeout_s": 60, "max_fix_rounds": 1}
def pre_review_gate_cfg():
    c = dict(DEFAULT_PRE_REVIEW_GATE, **(SETTINGS.get("local_pre_review_gate") or {}))
    c["enabled"] = bool(c.get("enabled", True))
    for k, d in (("step_timeout_s", 30), ("total_timeout_s", 60), ("max_fix_rounds", 1)):
        try: c[k] = max(0, int(c.get(k, d)))
        except Exception: c[k] = d
    return c
def _changed_packages(wt, base):
    r = git(wt, "diff", "--name-only", f"origin/{base}...HEAD")
    if r.returncode != 0: return []
    pkgs = set()
    for line in (r.stdout or "").splitlines():
        m = re.match(r"^packages/([^/]+)/", line.strip())
        if m: pkgs.add(m.group(1))
    return sorted(pkgs)
def _scoped_package_test_files(wt, pkgs):
    files = []
    for pkg in pkgs:
        d = os.path.join(wt, "packages", pkg, "dist")
        if not os.path.isdir(d): continue
        for root, _dirs, names in os.walk(d):
            for n in sorted(names):
                if n.endswith(".test.js") or n.endswith(".test.mjs"):
                    files.append(os.path.relpath(os.path.join(root, n), wt))
    return sorted(files)
def pre_review_gate_steps(wt, base):
    """Build the ordered fast local gate steps present in worktree wt."""
    steps = []
    if os.path.isfile(os.path.join(wt, "scripts", "secret-scan.mjs")):
        steps.append(("secret-scan", ["node", "scripts/secret-scan.mjs", "--check"]))
    if os.path.isfile(os.path.join(wt, "scripts", "check-commit-scope.mjs")):
        steps.append(("check-commit-scope", ["node", "scripts/check-commit-scope.mjs", "--base", f"origin/{base}"]))
    if os.path.isfile(os.path.join(wt, "scripts", "check-protected.mjs")):
        steps.append(("check-protected", ["node", "scripts/check-protected.mjs"]))
    pkg_json = os.path.join(wt, "package.json")
    if os.path.isfile(pkg_json):
        try:
            if (json.load(open(pkg_json, encoding="utf-8")).get("scripts") or {}).get("typecheck"):
                steps.append(("typecheck", ["npm", "run", "typecheck"]))
        except Exception: pass
    pkgs = _changed_packages(wt, base)
    if pkgs:
        steps.append(("scoped-tests", pkgs))
    return steps
def pre_review_as_agent(wt):
    """True when gate commands must run as bark-agent: the worktree is under AGENT_ROOT and this process is not already that user.
    Local/dev/unit-test worktrees stay on the runner user. Already running as bark-agent (no sudo in the sandbox) also stays direct."""
    if not in_agent_root(wt): return False
    import pwd
    try: return pwd.getpwuid(os.geteuid()).pw_name != AGENT_USER
    except Exception: return True   # fail closed: still invoke as bark-agent rather than write the worktree as the runner
def pre_review_gate_env_pairs(env):
    """KEY=VAL pairs a sandboxed gate command needs. sudo resets the environment, so these go on the argv, as agent_git_cmd does.
    Only the gate's own vars and PATH/locale: runner tokens in os.environ never reach bark-agent."""
    env = env or {}
    out, seen = [], set()
    path = env.get("PATH") or "/usr/local/bin:/usr/bin:/bin"
    out.append("PATH=" + path); seen.add("PATH")
    for k in ("LANG", "LC_ALL", "LC_CTYPE", "TZ", "BARK_BASE_REF", "BARK_COMMIT_SCOPE_BASE"):
        if k in env and env[k] is not None and k not in seen:
            out.append(f"{k}={env[k]}"); seen.add(k)
    try: n = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
    except Exception: n = 0
    if n > 0:
        out.append(f"GIT_CONFIG_COUNT={n}")
        for i in range(n):
            for suf in ("KEY", "VALUE"):
                k = f"GIT_CONFIG_{suf}_{i}"
                if k in env and env[k] is not None: out.append(f"{k}={env[k]}")
    return out
def pre_review_gate_invocation(cmd, wt, env):
    """(argv, cwd, env) for one pre-review gate command.
    Agent-root worktrees are owned by bark-agent (B1). typecheck writes dist/, and every other step runs node (and git) in that
    tree, so those commands run as bark-agent through `sudo -n -u`, the same host pattern as agent_git_cmd / as_agent.
    cwd is applied with `env -C` because sudo may leave the worktree. Non-sandbox worktrees keep the direct invocation."""
    cmd = list(cmd)
    if not pre_review_as_agent(wt): return cmd, wt, env
    argv = ["sudo", "-n", "-u", AGENT_USER, "-H", "--", "env", "-C", os.path.realpath(wt)] + pre_review_gate_env_pairs(env) + cmd
    return argv, "/", None
def run_pre_review_gate(it, wt, base):
    """Run the 15-30s $0 local pre-review gate in wt before push/review.
    Returns (ok, failed_step, excerpt)."""
    cfg = pre_review_gate_cfg()
    steps = pre_review_gate_steps(wt, base)
    if not steps: return True, "", ""
    env = dict(os.environ, BARK_BASE_REF=f"origin/{base}", BARK_COMMIT_SCOPE_BASE=f"origin/{base}")
    # T55 22 Dec: worktrees are owned by bark-agent (B1 sandbox) while a non-sandbox gate runs as the runner user, so git inside
    # scripts/secret-scan.mjs hit "dubious ownership" and the scan reported "could not complete repository or allowlist read".
    # Trust exactly this worktree for the gate's git calls (env-only, appended to any existing GIT_CONFIG_COUNT); no check is skipped.
    # Agent-root worktrees run the gate as bark-agent (pre_review_gate_invocation), which owns the tree, so tsc can write dist/.
    _n = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
    env.update({"GIT_CONFIG_COUNT": str(_n + 1), f"GIT_CONFIG_KEY_{_n}": "safe.directory", f"GIT_CONFIG_VALUE_{_n}": os.path.realpath(wt)})
    deadline = time.monotonic() + max(1, cfg["total_timeout_s"])
    for name, spec in steps:
        rem = deadline - time.monotonic()
        if rem <= 0:
            return False, name, f"total pre-review gate budget ({cfg['total_timeout_s']}s) exhausted before {name}"
        if name == "scoped-tests":
            tfiles = _scoped_package_test_files(wt, spec)
            if not tfiles: continue
            cmd = ["node", "--test", *tfiles]
        else:
            cmd = spec
        to = max(1, min(cfg["step_timeout_s"], int(rem)))
        run_cmd, run_cwd, run_env = pre_review_gate_invocation(cmd, wt, env)
        try:
            r = subprocess.run(run_cmd, cwd=run_cwd, env=run_env, capture_output=True, text=True, timeout=to)
        except subprocess.TimeoutExpired:
            return False, name, f"{name} timed out after {to}s"
        except OSError as e:
            return False, name, f"{name} exec error: {str(e)[:200]}"
        if r.returncode != 0:
            out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
            lines = [ln for ln in out.splitlines() if ln.strip()]
            excerpt = "\n".join(lines[-20:])[-1500:]
            return False, name, excerpt or f"{name} exited {r.returncode}"
    return True, "", ""

def _run_item(it):
    id = it["id"]; repo = REPOS[it["repo"]]
    base = repo["trunk"] if it["base"] in ("@trunk", "-", "") else it["base"]
    runner = item_runner(it); record_route(it, runner)   # queue-65: a Class 5 row routed to money-astra keeps that route to its end
    resume = os.path.exists(P("state", id, "wt-started"))
    sdel(id, "phase"); sdel(id, "parked"); sset(id, "waiting", "")   # queue-03: no phase or wait reason left from a run the runner lost (restart); queue-60: running again
    setstatus(id, "preparing"); sset(id, "start", now_s())
    try: wt, branch = prepare_wt(it, base, resume)
    except StartAborted as e:   # queue-09: a reused worktree that is stale in a way the runner must not fix by itself
        setstatus(id, "failed", f"start aborted (reused worktree, nothing changed): {str(e)[:300]}"); return
    sset(id, "wt-started", wt); pool_fit_wt(id, wt)
    item_prompt, impl_t, rev_t, fix_t, research_t = build_prompts(it, base, wt, branch, runner)
    if kind_of(it) == "research":
        return run_research(it, base, wt, runner, item_prompt, research_t, resume)
    resume_note = ("NOTE: an earlier run of this item was interrupted (usage limit or restart). The worktree may already contain partial work: "
                   "run `git status` and `git diff` first and continue from it instead of starting over.")
    if resume: impl_t_full = impl_t + "\n\n" + resume_note + "\n\n" + item_prompt
    else: impl_t_full = impl_t + "\n\n---\n\n# ITEM PROMPT\n\n" + item_prompt
    impl_t_full = with_full_check_override(impl_t_full, it)
    # implement (skip if a previous run already left commits and a PR exists)
    pr = sget(id, "pr"); text = ""
    cloud_done = False
    if cloud_item(id) and not (pr and commits_ahead(wt, base)):
        setstatus(id, "implementing"); log(f"{id}: implement on Claude Cloud (overflow)")
        with vc_watch(it, wt, base):
            cres, ctext = run_cloud_implement(it, wt, base, branch, impl_t_full, runner)
        if cres == "done":
            cloud_done, ok, text = True, True, ctext
        elif cres != "fallback":
            setstatus(id, "failed", f"cloud implement failed: {str(ctext)[:160]}"); return
        else:
            log(f"{id}: Claude Cloud fallback to local implement")
    if not cloud_done and not (pr and commits_ahead(wt, base)):
        setstatus(id, "implementing"); log(f"{id}: implement with {runner['key']}")
        with vc_watch(it, wt, base):   # queue-51: the runner's check starts once the agent's commit settles
            ok, text = run_agent(id, "implement", runner, wt, impl_t_full, "implement", resume_note)
        if ok and text.strip(): open(P("state", id, "implement-summary.md"), "w").write(text)
        if not ok and commits_ahead(wt, base) == 0:
            setstatus(id, "failed", f"implement failed: {text[:160]}"); return
    elif cloud_done:
        if ok and text.strip(): open(P("state", id, "implement-summary.md"), "w").write(text)
    n = commits_ahead(wt, base)
    if n == 0:
        if not is_dirty(wt):   # queue-49: an early stop for areas outside the item's scope reads as such for T3
            setstatus(id, "no-changes", areas_needed_note(id, text) or "no commits made"); return
        setstatus(id, "failed", "no commits made; uncommitted changes left in " + wt); return
    if is_dirty(wt):
        sset(id, "warn", "worktree had uncommitted changes after implement; cleaned with git reset --hard HEAD && git clean -fd before push/review")
        git(wt, "reset", "--hard", "HEAD")
        git(wt, "clean", "-fd")
    # Zero-Waste B2: 15-30s $0 local pre-review gate before push or LLM review
    _prg = pre_review_gate_cfg()
    if _prg["enabled"] and (not DRY or _prg.get("run_in_dry")):
        for _attempt in range(_prg["max_fix_rounds"] + 1):
            _gok, _gstep, _gout = run_pre_review_gate(it, wt, base)
            if _gok:
                log(f"{id}: local pre-review gate passed")
                break
            log(f"{id}: local pre-review gate failed at {_gstep} (attempt {_attempt + 1}/{_prg['max_fix_rounds'] + 1}): {_gout[:200]}")
            if _attempt >= _prg["max_fix_rounds"]:
                setstatus(id, "failed", f"local pre-review gate failed ({_gstep}): {_gout[:240]}"); return
            setstatus(id, "pre-review-fix", f"fixing local pre-review gate failure ({_gstep})")
            _fp = (fix_t + f"\n\n# LOCAL PRE-REVIEW GATE FAILURE ({_gstep})\n\n"
                   f"Fix this local gate failure and commit your fix before push/review:\n\n~~~\n{_gout}\n~~~\n\n---\n\n# ITEM PROMPT\n\n" + item_prompt)
            _fp = with_full_check_override(_fp, it)
            _fok, _ftxt = run_agent(id, "pre-review-fix", runner, wt, _fp, f"prereview-fix{_attempt + 1}", resume_note)
            if is_dirty(wt):
                git(wt, "reset", "--hard", "HEAD"); git(wt, "clean", "-fd")
            if not _fok and commits_ahead(wt, base) == 0:
                setstatus(id, "failed", f"local pre-review gate failed ({_gstep}); fix failed: {_ftxt[:160]}"); return
    vc_kick(it, wt, base, "implement")   # queue-51: one runner check per commit, read by the reviewers
    if not push(it, wt, branch):
        setstatus(id, "done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or "push failed"); return
    vc_kick(it, wt, base, "push")   # queue-51: a no-op unless push() re-committed the tree as a new commit (that commit gets its own check)
    pr = sget(id, "pr") or open_pr(it, wt, branch, base, runner["key"])
    if not pr: setstatus(id, "failed", "draft PR creation failed"); return
    sset(id, "pr", pr); sync_md(); log(f"{id}: draft PR {pr}")
    smf = P("state", id, "implement-summary.md")
    if os.path.exists(smf) and not sget(id, "summary-posted"):   # reviewers of fold-11b: the PR text was only the runner stub
        cf = P("state", id, "implement-summary-comment.md")
        open(cf, "w").write(f"**Implementer's summary** (item `{id}`, `{(LAST_EFF.get(id) or runner)['model']}`):\n\n" + open(smf).read()[-60000:])
        # queue-08: scanned first; not posted when it or the implement transcript had a secret-shaped hit. Marked either way, so a
        # resumed run does not try again (T3 posts it by hand after `bqueue secret-clear` if it was a false alarm).
        posted = post_agent_text(id, pr, cf, [smf, P("logs", id, "implement.json"), P("logs", id, "implement.err")])
        sset(id, "summary-posted", now_s() + ("" if posted else " (withheld: " + SECRET_NOTE + ")"))
    try: sync_merge_label(id)
    except Exception as e: log(f"{id}: merge-label sync failed: {str(e)[:200]}")
    # review + up to N fix rounds (fresh sessions; reviewer on claude per runner['review'])
    # rev-bq-07 rf7-003: the reviewer set (and the M10 money decision) is recomputed at every review round, so a fix push that adds
    # money files gets the Fable seat or the P4 hold on its re-review
    rev_runners = []
    rounds = SETTINGS["max_fix_rounds"]; verdict = None; last_review = ""
    # a restart continues at the round it was in instead of starting again at round 0 with fresh fix rounds (rev-bq-01 bq1-012).
    # queue-02: the recorded fix-round count is a floor for the round, also when review-round is gone (an item run again after it
    # ended, or a lost write), so the fix rounds of one item never add up to more than max_fix_rounds (owner 7 Dec 20:18).
    used = fix_rounds_used(id); rec_rnd = 0; pend = None
    if resume:
        try: rec_rnd = max(0, int(sget(id, "review-round") or 0))
        except ValueError: rec_rnd = 0
        try: pend = json.load(open(P("state", id, "fix-pending.json")))
        except Exception: pend = None
        if not isinstance(pend, dict): pend = None
    floor = used - 1 if pend and pend.get("round") == used else used   # fix round `used` was started and never pushed: finish it
    start_rnd = min(max(rec_rnd, floor), rounds)
    if pend and pend.get("round") != start_rnd + 1: pend = None   # a stale record (its fix was pushed before the restart)
    if start_rnd or pend: log(f"{id}: continuing at review round {start_rnd} ({used} of {rounds} fix round(s) used)" + (f"; fix round {pend.get('round')} was in progress" if pend else ""))
    for rnd in range(start_rnd, rounds + 1):
        sset(id, "review-round", rnd)
        before = None; auto = []   # queue-55: the test paths with which the runner decided this round's owner items (fix-pending.json keeps them)
        if pend and pend.get("round") == rnd + 1 and rnd < rounds:   # the review of this round was finished; its fix was interrupted
            text = pend.get("text", ""); verdict = tuple(pend.get("verdict", (1, 0, 0))); before = pend.get("before"); last_review = text
            blocking, high, owner_dec = verdict
            auto, why = auto_test_pending(it, pend)
            if why:
                setstatus(id, "done-blocked", f"needs Charlie's decision on {owner_dec} item(s) (scope/gate/waiver; see the round-{rnd} review comment); "
                          f"no fix round run; queue-55: {why}"); return
        else:
            texts = []; verdicts = []; seat_ok = False; reviewed = []
            if vc_cfg()["handoff"]:   # TCW: the implement or fix agent ended after its commit; a red runner check is fixed before the review
                end = vc_handoff_fix(it, wt, base, branch, runner, fix_t, item_prompt, resume_note, rnd)
                if end: setstatus(id, *end); return
            rsha = ("dirty:" if is_dirty(wt) else "") + git(wt, "rev-parse", "HEAD").stdout.strip()
            sset(id, "reviewed-sha", rsha)   # rev-bq-04 bq1-002 (c)
            rev_runners = reviewers_for(it, runner)
            done_ri = []; vnote = None; prior = None
            for ri in review_order(rev_runners):   # queue-03 F2: reviewers whose pool is not paused go first; a paused one waits last
                rev_runner = rev_runners[ri]; done_ri.append(ri)
                tag0 = f"review{rnd}" + ("" if ri == 0 else f"-r{ri+1}")
                saved = saved_review(id, rnd, rsha, ri, rev_runner["key"])
                if saved:   # queue-02: this reviewer already reviewed this head in this round before the restart: not paid twice
                    v = tuple(saved["verdict"]); text = str(saved.get("text", ""))
                    log(f"{id}: review round {rnd} reviewer {ri+1} ({rev_runner['key']}) kept from before the restart: {saved.get('file')}")
                    if saved.get("seat"): seat_ok = True
                    if not saved.get("posted"):   # the restart came between writing the file and posting it
                        rf = P(saved["file"]) if saved.get("file") else ""
                        if rf and os.path.isfile(rf):
                            posted = post_agent_text(id, pr, rf, [P("logs", id, t + x) for t in saved.get("tags", []) for x in (".json", ".err")])
                            save_verdict(id, rnd, rsha, ri, dict(saved, posted=True if posted else "withheld"))
                    texts.append(f"## Reviewer {ri+1}: {saved.get('model') or rev_runner['model']}\n\n{text}"); verdicts.append(v); reviewed.append((ri, v, text))
                    continue
                v = None; text = ""; rtags = []
                if vnote is None: vnote = vc_review_note(it, wt, base, rsha)   # queue-51: once per round, for every reviewer of this head
                if prior is None: prior = prior_round_note(it, rnd, rsha, wt, base)   # queue-58: once per round; "" in round 0
                for attempt in range(2):  # one retry if the verdict line is missing
                    setstatus(id, ("reviewing" if rnd == 0 else f"re-review-{rnd}") + ("" if ri == 0 else f" ({rev_runner['key']})"))
                    prompt = rev_t + ("\n\n" + vnote if vnote else "") + f"\n\nReview round: {rnd}.\n\n---\n\n# ITEM PROMPT (what was asked)\n\n" + item_prompt + prior
                    rtags.append(tag0 + ("" if attempt == 0 else "b"))
                    ok, text = run_agent(id, "review", rev_runner, wt, prompt, rtags[-1], resume_note)
                    v = parse_review(text) if ok else None
                    if v: break
                seat = bool(v and fable_seat_counts(LAST_EFF.get(id) or {}))
                if seat: seat_ok = True   # bq7-005: this review filled the M10 Fable seat
                os.makedirs(REVIEWS, exist_ok=True)
                rf = new_review_file(id, rnd, ri)   # queue-02: never overwrites an earlier reviews/<id>.roundN*.md
                hdr = (f"**Fresh-session review, round {rnd}" + ("" if len(rev_runners) == 1 else f", reviewer {ri+1} of {len(rev_runners)}") +
                       f"** by `{(LAST_EFF.get(id) or rev_runner)['model']}` ({effective_effort(LAST_EFF.get(id) or rev_runner)})" +   # queue-03 F7: the effort that ran
                       ({"fable": " **running as the Fable-limit fallback (owner 8 Dec 11:51)**", "fable-pace": " **running on Opus because Fable is paced (owner 9 Dec M11)**"}.get((LAST_EFF.get(id) or {}).get("fallback"), "")) +
                       f" of an item implemented by `{runner['key']}`. "
                       "Same-model or cross-model AI review is not an independent or human audit.\n\n")
                with open(rf, "x") as f: f.write(hdr + (text if v else (text or "(no review output)") + "\n\nREVIEW OUTPUT UNPARSABLE"))
                entry = {"key": rev_runner["key"], "model": rev_runner["model"], "verdict": list(v) if v else None, "text": text,
                         "file": relhome(rf), "tags": rtags, "seat": seat, "posted": False, "at": now_s()}
                if v: save_verdict(id, rnd, rsha, ri, entry)   # recorded before posting, so a restart neither re-runs nor re-writes it
                # queue-08: a review whose file or transcript had a secret-shaped hit is never posted to GitHub
                posted = post_agent_text(id, pr, rf, [P("logs", id, t + x) for t in rtags for x in (".json", ".err")])
                if v: save_verdict(id, rnd, rsha, ri, dict(entry, posted=True if posted else "withheld"))
                texts.append(f"## Reviewer {ri+1}: {rev_runner['model']}\n\n{text}"); verdicts.append(v); reviewed.append((ri, v, text))
            texts = [t for _, t in sorted(zip(done_ri, texts))]   # back in reviewer order for the fix prompt
            text = "\n\n".join(texts) if len(texts) > 1 else (texts[0].split("\n\n", 1)[1] if texts else ""); last_review = text
            if any(v is None for v in verdicts):
                setstatus(id, "done-blocked", "review output unparsable; PR left draft for a human"); return
            verdict = tuple(sum(v[k] for v in verdicts) for k in range(3))  # combined: every reviewer must be clean
            blocking, high, owner_dec = verdict
            if runner.get("key") == "money-astra":
                try: c5_opus_shadow_record(it, pr, reviewed, rev_runners)
                except Exception as e: log(f"{id}: c5 shadow tracker write failed: {str(e)[:120]}")
            if blocking == 0 and high == 0 and owner_dec == 0:
                if seat_ok and re.fullmatch(r"[0-9a-f]{40}", rsha): sset(id, "fable-reviewed-sha", rsha)   # read by the label step (bq7-005)
                setstatus(id, "done", f"clean after review round {rnd}"); return
            if owner_dec > 0:   # queue-55: test-file widen-areas lines only: the runner widens the areas, the fix round below adds the tests
                auto = auto_test_areas(it, rnd, rounds, rsha, [(v, t) for _ri, v, t in sorted(reviewed, key=lambda x: x[0])])
                if auto: item_prompt, impl_t, rev_t, fix_t, research_t = build_prompts(it, base, wt, branch, runner)   # the new areas
            if blocking == 0 and owner_dec > 0 and not auto:  # only Charlie can clear these, unless queue-55 decided them above; a fix round cannot (glitch 2026-12-08: rf-venue-quotes burned 2 rounds)
                setstatus(id, "done-blocked", f"needs Charlie's decision on {owner_dec} item(s) (scope/gate/waiver; see the round-{rnd} review comment); no fix round run"
                          + (f"; residual-high={high}" if high else "")); return
            if rnd == rounds: break
        pend = None
        if rnd + 1 > rounds or fix_rounds_used(id) > rnd + 1:   # queue-02: never past the per-item cap (cannot happen after the floor above; fail closed)
            setstatus(id, "done-blocked", f"fix-round cap reached ({fix_rounds_used(id)} of {rounds} used); review still blocking (blocking={blocking} high={high} owner-decision={owner_dec}); PR left draft"); return
        setstatus(id, f"fix-{rnd+1}", f"queue-55: the runner decided the owner item(s) of the review: {', '.join(auto)[:200]} joined the areas (test files only); fix round {rnd+1} adds the tests"
                  if auto else None)
        log(f"{id}: fix round {rnd+1} of {rounds} (blocking={blocking} high={high})")
        fprompt = fix_t + f"\n\nFix round {rnd+1} of {rounds}.\n\n{FIX_BATCH_NOTE}\n\n" + (auto_test_note(auto) + "\n\n" if auto else "") + \
                  f"# REVIEW FINDINGS TO FIX\n\n{text}\n\n---\n\n# ITEM PROMPT\n\n{item_prompt}"
        fprompt = with_full_check_override(fprompt, it)
        if before is None: before = commits_ahead(wt, base)
        # fix-pending first, then the count: a restart in between finds the record and finishes this same fix round
        tmp = P("state", id, "fix-pending.json.tmp")
        with open(tmp, "w") as f: json.dump({"round": rnd + 1, "verdict": list(verdict), "before": before, "text": text,
                                             **({"auto_test_areas": auto} if auto else {})}, f)
        os.replace(tmp, P("state", id, "fix-pending.json"))
        if fix_rounds_used(id) < rnd + 1: sset(id, "fix-rounds", rnd + 1)
        with vc_watch(it, wt, base):
            ok, ftext = run_agent(id, "fix", runner, wt, fprompt, f"fix{rnd+1}", resume_note)
        if not ok and commits_ahead(wt, base) == before:
            setstatus(id, "done-blocked", f"fix round {rnd+1} failed: {ftext[:120]}"); return
        vc_kick(it, wt, base, f"fix round {rnd+1}")
        if not push(it, wt, branch):
            setstatus(id, "done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or "push failed after fix"); return
        vc_kick(it, wt, base, f"push after fix round {rnd+1}")   # queue-51: as after implement
        sset(id, "review-round", rnd + 1); sdel(id, "fix-pending.json")   # round first: a restart in between re-reviews, it does not re-fix
    setstatus(id, "done-blocked", f"review still blocking after {rounds} fix rounds (blocking={verdict[0]} high={verdict[1]} owner-decision={verdict[2]}); PR left draft")

# ---------- trunk baseline (queue-10, T3 server audit 9 Dec 2026 15:15: CPU is the queue's limit) ----------
# Every bark-recon reviewer used to run the protected-regions check and `check-all --from audit-status` on origin/<base> in a
# throwaway clone, and every one got the same result for the same trunk commit. The runner now runs them once per trunk SHA,
# in the bark-agent sandbox (unit bqv-baseline-<repo>, one at a time), and publishes the output read-only for agents under
# <root>/<repo>/<sha>/: protected.txt, check-from-audit-status.txt, exit-codes.json, and `done` written last. A folder without
# `done` is never complete. templates/review.md point 4 reads it when `done` exists and otherwise falls back to the old way.
# Off switch: settings trunk_baseline.enabled = false (HOWTO "Trunk baseline").
# Default repo: BLOOM (t226, 11 Dec 2026: BLOOM main is the single trunk; bark-recon is read-only and takes no new items).
TB_ROOT = "/srv/bark-queue/baseline"
TB_SETUP = "npm ci --no-audit --no-fund && npm run build"
TB_CHECKS = (("protected", "protected.txt", "node scripts/check-protected.mjs"),
             ("check-from-audit-status", "check-from-audit-status.txt", "node scripts/check-all.mjs --from audit-status"))
TB_SHA_RE = re.compile(r"[0-9a-f]{40}")
class BcColdRerun(Exception):
    """PR-BQ-B: a run on the build cache went wrong in a way the cache could have caused; the caller runs it once more, cold."""
def bc_blames_mount(plan, rc, out, err): return bool(rc not in (0, 124) and plan.golden and BC_RO_RE.search((out or "") + (err or "")))
def tb_pinned(cmd, sha):
    """queue-10b (review finding round 2 r2 of queue-10): every baseline step runs with BARK_BASE_REF and BARK_COMMIT_SCOPE_BASE
    pinned to the trunk SHA itself. Without them check-protected.mjs and base-ref.mjs fall back to origin/main, a ref in the shared
    agent clone that the baseline no longer fetches (tb_ref) and that every agent sandbox can move. The reviewer's fallback clones
    origin/<base> fresh, so there origin/main is exactly that SHA: pinning to the SHA computes the cached result the same way."""
    if not TB_SHA_RE.fullmatch(str(sha)): raise ValueError(f"bad trunk baseline SHA {sha!r}")
    return f"export BARK_BASE_REF={sha} BARK_COMMIT_SCOPE_BASE={sha}; {cmd}"
TB_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
TB_MODES = ("on-demand", "every-sha")   # queue-50: on-demand is the default; every-sha is queue-10's behaviour (the rollback)
def tb_cfg():
    """settings.trunk_baseline with its defaults. Only false (or 0, "false", "off", "no") switches it off.
    queue-50: mode is "on-demand" or "every-sha". Any other value reads as on-demand, which never starts a run without a request;
    mode_raw keeps the value as written so the STATUS.md line can name it."""
    c = SETTINGS.get("trunk_baseline")
    c = c if isinstance(c, dict) else {}
    def num(k, d, low=1):
        try: return max(low, int(c.get(k, d)))
        except Exception: return d
    mode = str(c.get("mode", TB_MODES[0])).strip().lower()
    return {"enabled": c.get("enabled", True) not in (False, 0, "false", "off", "no"),
            "repos": [r for r in (c.get("repos") if isinstance(c.get("repos"), list) else ["BLOOM"]) if isinstance(r, str)],
            "root": str(c.get("root") or TB_ROOT), "keep": num("keep", 20), "poll_seconds": num("poll_seconds", SETTINGS.get("gh_poll_seconds", 120)),
            "timeout_s": num("timeout_s", SETTINGS.get("later_gates_timeout_s", 5400)), "max_attempts": num("max_attempts", 2),
            "setup": str(c.get("setup") or TB_SETUP),
            "mode": mode if mode in TB_MODES else TB_MODES[0], "mode_raw": c.get("mode", TB_MODES[0]),
            "request_dir": str(c.get("request_dir") or P("reports", "baseline-requests")),
            "request_poll_seconds": num("request_poll_seconds", SETTINGS.get("poll_seconds", 30)),
            "request_ttl_s": num("request_ttl_s", 7200), "max_behind": num("max_behind", 200),
            "wait_s": num("wait_s", 300, 0), "wait_max_s": num("wait_max_s", 1800, 0), "eta_default_s": num("eta_default_s", 1800)}
def tb_dir(repo, sha, root=None):
    """<root>/<repo>/<sha>. Refuses anything that is not a plain repo name and a full 40-hex SHA, so no path can leave the root."""
    if not TB_REPO_RE.fullmatch(str(repo)) or not TB_SHA_RE.fullmatch(str(sha)): raise ValueError(f"bad trunk baseline key {repo!r} {sha!r}")
    return os.path.join(root or tb_cfg()["root"], repo, sha)
def tb_ready(repo, sha, root=None):
    try: return os.path.isfile(os.path.join(tb_dir(repo, sha, root), "done"))
    except ValueError: return False
def tb_repo_path(repo):
    """The bark-agent clone the baseline worktree is made from (the same one items use); cloned like prepare_wt when missing."""
    rpath = agent_repo_path(repo)
    if not os.path.isdir(os.path.join(rpath, ".git")):
        r = sh(agent_git_cmd(["clone", "-q", f"https://github.com/{REPOS[repo]['slug']}.git", rpath]), cwd="/")
        if r.returncode != 0: raise RuntimeError("agent clone failed: " + r.stderr.strip()[-300:])
    return rpath
def tb_worktree(repo):
    """Inside the baseline unit's own private tmp (bark-agent, mode 700; bound as /tmp only into bqv-baseline-<repo>), never under
    the shared wt/ that every agent sandbox mounts read-write, so no other lane can change the trunk tree during the run. The refs
    live in the shared clone; the base the checks compare against is pinned to the SHA by environment variable (tb_pinned)."""
    return f"{agent_tmpdir('baseline-' + repo)}/wt"
def tb_sandbox_path(repo, wt):
    """The path the sandbox sees for a host path inside the unit's tmp (its tmp is mounted at /tmp)."""
    tdir = agent_tmpdir(f"baseline-{repo}")
    return "/tmp" + wt[len(tdir):] if wt == tdir or wt.startswith(tdir + "/") else wt
def tb_ref(trunk):
    """The ref only the baseline fetches into. Review finding (round 1): fetching into refs/remotes/origin/<trunk> raced the
    `git fetch origin <base>` every item start runs in the same clone (prepare_wt; "cannot lock ref" failed the item) and moved
    origin/<trunk> under live reviewers; nothing else in the runner writes refs/bark-baseline/."""
    return f"refs/bark-baseline/{trunk}"
def tb_trunk_sha(repo):
    """Fetch the repo's trunk into the agent clone's private baseline ref (tb_ref; refs/remotes/ and FETCH_HEAD are left alone)
    and return its SHA ("" when it cannot be read; raises when the fetch fails). `--refmap=` is needed as well: without it git also
    updates refs/remotes/origin/<trunk> through the configured fetch refspec (the "opportunistic" update), and the race stays."""
    trunk = REPOS[repo]["trunk"]; rpath = tb_repo_path(repo)
    f = git(rpath, "fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin", f"+refs/heads/{trunk}:{tb_ref(trunk)}")
    if f.returncode != 0: raise RuntimeError(f"git fetch origin {trunk} failed: {' '.join(f.stderr.split())[:200] or 'rc ' + str(f.returncode)}")
    sha = git(rpath, "rev-parse", "--verify", "-q", f"{tb_ref(trunk)}^{{commit}}").stdout.strip()
    return sha if TB_SHA_RE.fullmatch(sha) else ""
def _tb_write(d, name, text):
    """One published file: written beside, then renamed in, mode 0644 (agents read it; only the runner can write it)."""
    tmp = os.path.join(d, f".{name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f: f.write(text)
    os.chmod(tmp, 0o644); os.replace(tmp, os.path.join(d, name))
def tb_publish(repo, sha, outputs, codes, root=None):
    """Publish one baseline: any leftover folder for this SHA (an interrupted run; it has no `done`) is removed first, then the
    output files and exit-codes.json are written, and `done` last, so a reader that sees `done` sees every other file complete."""
    d = tb_dir(repo, sha, root); parent = os.path.dirname(d)
    os.makedirs(parent, exist_ok=True); os.chmod(parent, 0o755)
    if os.path.islink(d): os.unlink(d)
    elif os.path.lexists(d): shutil.rmtree(d)
    os.makedirs(d); os.chmod(d, 0o755)
    for name, text in outputs.items(): _tb_write(d, name, text)
    _tb_write(d, "exit-codes.json", json.dumps(codes, indent=2, sort_keys=True) + "\n")
    _tb_write(d, "done", f"{sha}\n{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}\n")
    return d
def tb_prune(repo, root=None, keep=None):
    """Keep the newest `keep` (settings trunk_baseline.keep, 20) SHA folders of the repo, newest by the time of `done` (the folder's
    own time when it has none); remove the rest. Only 40-hex folder names are ever removed. Returns the removed SHAs."""
    base = os.path.join(root or tb_cfg()["root"], repo)
    keep = keep or tb_cfg()["keep"]
    if not TB_REPO_RE.fullmatch(str(repo)) or not os.path.isdir(base) or os.path.islink(base): return []
    def when(s):
        try: return os.path.getmtime(os.path.join(base, s, "done"))
        except OSError:
            try: return os.lstat(os.path.join(base, s)).st_mtime
            except OSError: return 0
    shas = sorted((s for s in os.listdir(base) if TB_SHA_RE.fullmatch(s)), key=lambda s: (when(s), s), reverse=True)
    gone = []
    for s in shas[keep:]:
        p = os.path.join(base, s)
        try:
            if os.path.islink(p) or not os.path.isdir(p): os.unlink(p)
            else: shutil.rmtree(p)
            gone.append(s)
        except OSError as e: log(f"trunk baseline {repo}: could not remove {s[:12]}: {str(e)[:120]}")
    return gone
def tb_run_step(repo, wt, cmd, timeout, **kw):
    """One command in the baseline worktree as bark-agent in the sandbox (like verify_later_gates' bqv unit). (rc, stdout, stderr);
    rc 124 on a timeout. kw: the build cache's binds (BcPlan.kw), nothing without it."""
    id = f"baseline-{repo}"
    full = sandbox_cmd(id, tb_sandbox_path(repo, wt), ["bash", "-c", cmd], "bqv", **kw)
    cpus = agent_cpus(id)
    if cpus: full = full[:full.index("--")] + ["-p", f"CPUAffinity={cpus.replace(',', ' ')}"] + full[full.index("--"):]
    p = subprocess.Popen(full, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try: o, e = p.communicate(timeout=timeout); return p.returncode, o or "", e or ""
    except subprocess.TimeoutExpired:
        stop_unit(f"bqv-{id}")
        try: o, e = p.communicate(timeout=60)
        except Exception: o, e = "", ""
        return 124, o or "", (e or "") + f"\n(timed out after {timeout} s)\n"
def tb_output(repo, sha, cmd, rc, out, err):
    return (f"# bark-queue trunk baseline (queue-10): {repo} at {sha}\n# command: {cmd}\n# base: BARK_BASE_REF={sha} BARK_COMMIT_SCOPE_BASE={sha}\n# exit code: {rc}\n"
            f"# --- stdout ---\n{out}{'' if not out or out.endswith(chr(10)) else chr(10)}# --- stderr ---\n{err}")
def tb_compute(repo, sha, cold=False):
    """Make a fresh worktree at `sha`, run the setup and the two trunk checks in it, and publish. Returns "published",
    "setup-failed", "timeout", "moved" (HEAD changed during the run) or "withheld" (a secret-shaped span in the output: nothing is
    published, the reviewers fall back to running the trunk checks themselves), or "changed" (a tracked or untracked, not ignored,
    file differs from the commit after the run: nothing is published, like verify_later_gates' bq4-003 guard (i)).
    PR-BQ-B: with build_cache on, the setup may use the store; a run that fails with it is done again with `cold`, without it."""
    c = tb_cfg(); rpath = tb_repo_path(repo); wt = tb_worktree(repo); tdir = agent_tmpdir(f"baseline-{repo}")
    private = wt.startswith(tdir + "/")
    if private:   # the unit's own tmp (bark-agent, 700): the runner (bark) cannot look inside, so everything there runs as bark-agent
        subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, tdir], cwd="/", capture_output=True)
    git(rpath, "worktree", "remove", "--force", wt)   # the previous SHA's worktree (rc ignored when there is none)
    if private: subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", wt], cwd="/", capture_output=True)   # a leftover git does not know
    elif os.path.lexists(wt): raise RuntimeError(f"could not remove the old baseline worktree {wt}")
    git(rpath, "worktree", "prune")
    git(rpath, "worktree", "add", "-q", "--detach", wt, sha, check=True)   # refuses a folder that is still there and not empty
    if git(wt, "rev-parse", "HEAD").stdout.strip() != sha: raise RuntimeError(f"baseline worktree {wt} is not at {sha[:12]}")
    started = time.time()
    log(f"trunk baseline {repo}: running the trunk checks once at {sha[:12]} (setup, check-protected, check-all --from audit-status; queue-10)")
    plan = BcPlan(); setup = c["setup"]
    if setup == TB_SETUP and not cold and bc_cfg()["enabled"]:
        inst, build = TB_SETUP.split(" && "); plan = bc_plan(repo, wt, vc_node_major(), inst, build); setup = f"{plan.install(inst)} && {plan.build(build)}"
    try: return tb_checks(repo, sha, c, wt, plan, setup, started)
    except BcColdRerun as e: log(f"trunk baseline {repo} at {sha[:12]}: {e} with the build cache; again without it (PR-BQ-B)")
    finally: plan.close()
    return tb_compute(repo, sha, cold=True)
def tb_checks(repo, sha, c, wt, plan, setup, started):
    """tb_compute's steps in the worktree it made. Raises BcColdRerun when a run on the build cache must be done again without it."""
    codes = {"repo": repo, "sha": sha, "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
             "commands": {"setup": setup, **{k: cmd for k, _, cmd in TB_CHECKS}},
             "base": {"BARK_BASE_REF": sha, "BARK_COMMIT_SCOPE_BASE": sha}}
    if plan.enabled: codes["build_cache"] = plan.record()
    rc, o, e = tb_run_step(repo, wt, tb_pinned(setup, sha), c["timeout_s"], **plan.kw())
    codes["setup"] = rc
    if rc not in (0, 124) and plan.warm: raise BcColdRerun(f"setup failed rc={rc}: {scrub(' '.join((e or o).split())[-200:])}")
    if rc != 0:
        log(f"trunk baseline {repo} at {sha[:12]}: setup failed rc={rc}: {scrub(' '.join((e or o).split())[-300:])}; reviewers fall back to running the trunk checks")
        return "timeout" if rc == 124 else "setup-failed"
    outputs = {}
    for key, fname, cmd in TB_CHECKS:
        rc, o, e = tb_run_step(repo, wt, tb_pinned(cmd, sha), c["timeout_s"], **plan.kw())
        if bc_blames_mount(plan, rc, o, e): raise BcColdRerun(f"{key} could not write to node_modules")
        if rc == 124:
            log(f"trunk baseline {repo} at {sha[:12]}: {cmd} timed out; nothing published"); return "timeout"
        codes[key] = rc; outputs[fname] = tb_output(repo, sha, cmd, rc, o, e)
    if git(wt, "rev-parse", "HEAD").stdout.strip() != sha:
        log(f"trunk baseline {repo}: the worktree left {sha[:12]} during the run; result discarded"); return "moved"
    st = git(wt, "status", "--porcelain", "--untracked-files=normal")
    changed = [x[3:] for x in st.stdout.splitlines() if x.strip()]
    if st.returncode != 0 or changed:   # review finding (round 0): a result from a tree that is not the trunk commit is never published
        why = f"git status rc={st.returncode}" if st.returncode != 0 else f"{len(changed)} changed or untracked file(s), first {changed[0][:80]}"
        if plan.warm: raise BcColdRerun(f"the tree changed during the run ({scrub(why)})")
        log(f"trunk baseline {repo} at {sha[:12]}: the tree changed during the run ({scrub(why)}); nothing published, reviewers fall back"); return "changed"
    codes["finished"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    codes["seconds"] = int(time.time() - started)
    # queue-08: agents read these files; a secret-shaped span (a false hit included) means nothing is published for this SHA
    kinds = sorted({k for t in outputs.values() for k in ss_redact(t)[1]})
    if kinds:
        log(f"trunk baseline {repo} at {sha[:12]}: secret-shaped output ({', '.join(kinds)}; the value is not logged); not published, reviewers fall back"); return "withheld"
    tb_publish(repo, sha, outputs, codes)
    log(f"trunk baseline {repo} at {sha[:12]}: published (protected rc={codes['protected']}, check-all --from audit-status rc={codes['check-from-audit-status']}, {codes['seconds']} s)")
    return "published"
_tb = {"thread": None, "last": 0.0, "tries": {}, "err": {}}
def tb_every_sha_pass(c):
    """mode every-sha (queue-10, the instant rollback of queue-50): one pass over the configured repos: fetch the trunk, compute
    the baseline for a SHA not done yet (at most max_attempts runs per SHA per runner process), prune old SHAs."""
    for repo in c["repos"]:
        if repo not in REPOS or not TB_REPO_RE.fullmatch(repo): continue
        try:
            sha = tb_trunk_sha(repo)
            _tb["err"].pop(repo, None)
            if sha and not tb_ready(repo, sha) and _tb["tries"].get((repo, sha), 0) < c["max_attempts"]:
                _tb["tries"][(repo, sha)] = _tb["tries"].get((repo, sha), 0) + 1
                if tb_run_one(repo, sha, [], [], "every-sha") == "withheld": _tb["tries"][(repo, sha)] = c["max_attempts"]
            tb_prune(repo)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:200]}"
            if _tb["err"].get(repo) != msg: log(f"trunk baseline {repo}: {msg} (tries again in {c['poll_seconds']} s)")
            _tb["err"][repo] = msg
def trunk_baseline_pass():
    """One pass, in the single baseline thread (never in parallel with itself): mode on-demand (queue-50, the default) runs only
    requested SHAs (tb_demand_pass); mode every-sha runs each new trunk tip (tb_every_sha_pass)."""
    c = tb_cfg()
    return tb_every_sha_pass(c) if c["mode"] == "every-sha" else tb_demand_pass(c)
def trunk_baseline_tick(now=None):
    """Called on every runner loop: start a baseline pass when none is running. every-sha: when poll_seconds passed since the last
    start, so a new trunk SHA is picked up within one poll. on-demand (queue-50): only when a request is waiting (tb_has_work: a
    file in the inbox, or a pending or interrupted request in a queue.json), at most every request_poll_seconds (poll_seconds
    while the last pass ended in an error). No request, no pass: not even a fetch. True when a pass started."""
    c = tb_cfg(); now = now or time.time()
    if DRY or not c["enabled"] or not _IS_RUNNER[0]: return False
    if _tb["thread"] and _tb["thread"].is_alive(): return False
    every = c["poll_seconds"] if c["mode"] == "every-sha" or _tb["err"] else c["request_poll_seconds"]
    if now - _tb["last"] < every: return False
    if c["mode"] != "every-sha" and not tb_has_work(c): return False
    _tb["last"] = now
    th = threading.Thread(target=trunk_baseline_pass, daemon=True, name="trunk-baseline"); _tb["thread"] = th; th.start()
    return True

# ---------- trunk baseline on demand (queue-50, T3 t321; load t320: queue verification + CI used ~15.8 of 16 cores) ----------
# Mode every-sha ran the trunk checks at every new trunk SHA: 64 runs of 1500-2170 s on 14 Dec, back to back, and most reviewers
# still met a SHA with no `done`. Mode on-demand (the default) runs them only for a SHA a reviewer asked for, after a gate failed on
# its branch: `bqueue baseline-request <repo> <sha> --gate <gate>`. The newest trunk SHA asked for runs first.
# The inbox: agents cannot write under the baseline root (the runner's own; /srv/bark-queue is bound read-only into every agent
# unit), so the helper drops an empty file named <repo>@<sha>@<requester>@<exact|newer>@<gate> into trunk_baseline.request_dir
# (default reports/baseline-requests; reports/ is the one folder every agent unit may write). The runner reads only names, never
# content and never through a link, deletes each one it read, and keeps the queue in <root>/<repo>/queue.json (0644, read-only
# for agents). The helper reads that file for "pending", the queue position and the ETA.
# Exact SHA: a request is only ever answered with its own SHA's folder. Only a requester that passed --accept-newer may be given a
# newer trunk SHA's baseline (the newest requested or published one) instead, and the helper then names that SHA.
# Every run, both modes: one log line with the outcome, seconds and requester ids, and a row in <root>/runs.tsv (STATUS.md's
# daily count). docs/howto.d/queue-50-baseline-on-demand.md.
TB_REQ_RE = re.compile(r"(?P<repo>[A-Za-z0-9][A-Za-z0-9._-]{0,63})@(?P<sha>[0-9a-f]{40})@(?P<by>[A-Za-z0-9][A-Za-z0-9._-]{0,79})"
                       r"@(?P<accept>exact|newer)@(?P<gate>[A-Za-z0-9][A-Za-z0-9._-]{0,39})")
TB_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
TB_RUNS_COLS = ("at", "repo", "sha", "outcome", "seconds", "mode", "requested_by", "gates")
TB_OUTCOME_WHY = {"setup-failed": "the setup (npm ci, build) failed", "timeout": "a step timed out", "moved": "the worktree left the SHA",
                  "changed": "the tree changed during the run", "withheld": "secret-shaped output was withheld", "error": "the run raised an error"}
TB_KEEP_RECORDS = 200   # ended and dropped records kept in queue.json (newest by time)
TB_TMP_GRACE_S = 120    # a helper's half-written ".<name>.tmp" younger than this is left alone
def tb_slug(text, n=40):
    """A requester id or a gate name as the inbox name takes it: runs of other characters become "-", at most n characters."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-._")[:n].strip("-._")
def tb_request_name(repo, sha, by, accept_newer, gate):
    """The inbox file name of one request. Raises ValueError for anything that is not a plain repo name, a full SHA, an id and a gate."""
    name = f"{repo}@{sha}@{by}@{'newer' if accept_newer else 'exact'}@{gate}"
    if not TB_REPO_RE.fullmatch(str(repo)) or not TB_REQ_RE.fullmatch(name): raise ValueError(f"bad trunk baseline request {name[:200]!r}")
    return name
def _tb_open_dir(d):
    """A descriptor of folder d itself; refuses a symlink (O_NOFOLLOW), so nothing is ever read or deleted through a link."""
    return os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
def tb_request_write(repo, sha, by, accept_newer, gate, c=None):
    """The helper's side: one request file in the inbox (made when missing), written beside and renamed in. The same requester
    asking again for the same SHA replaces its own file (one request; its time is renewed). Returns the path."""
    c = c or tb_cfg(); name = tb_request_name(repo, sha, by, accept_newer, gate); d = c["request_dir"]
    try: os.mkdir(d, 0o775)
    except FileExistsError: pass
    fd = _tb_open_dir(d)
    try:
        tmp = f".{uuid.uuid4().hex}.tmp"
        f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o664, dir_fd=fd)
        try: os.write(f, (datetime.datetime.now().astimezone().isoformat(timespec="seconds") + "\n").encode())
        finally: os.close(f)
        os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
    finally: os.close(fd)
    return os.path.join(d, name)
def tb_inbox_take(c, now=None):
    """The runner's side: {repo: [request]} from the inbox names, oldest name first; every entry read is deleted (a helper's
    temporary file only once it is TB_TMP_GRACE_S old). A name that is not a request, a symlink or a request for a repo with no
    baseline is deleted and logged. A request is {sha, by, newer, gate, at}; at is the file's time, never later than now."""
    now = now or time.time(); out = {}
    try: fd = _tb_open_dir(c["request_dir"])
    except FileNotFoundError: return out
    except OSError as e:
        log(f"trunk baseline: request folder {c['request_dir']} not read ({type(e).__name__}: a link, or no access); no request taken"); return out
    try:
        for name in sorted(os.listdir(fd)):
            try: st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError: continue
            if stat.S_ISDIR(st.st_mode): continue
            if name.startswith(".") and stat.S_ISREG(st.st_mode) and now - st.st_mtime < TB_TMP_GRACE_S: continue
            m = TB_REQ_RE.fullmatch(name)
            ok = bool(m) and stat.S_ISREG(st.st_mode) and m["repo"] in c["repos"] and m["repo"] in REPOS
            if ok: out.setdefault(m["repo"], []).append({"sha": m["sha"], "by": m["by"], "newer": m["accept"] == "newer", "gate": m["gate"],
                                                       "at": int(min(st.st_mtime, now))})
            elif not name.startswith("."):
                why = "a link or not a file" if m else "not <repo>@<sha>@<id>@<exact|newer>@<gate>"
                if m and stat.S_ISREG(st.st_mode): why = f"repo {m['repo']} has no trunk baseline (trunk_baseline.repos)"
                log(f"trunk baseline: request {scrub(name[:120])!r} ignored and removed: {why}")
            try: os.unlink(name, dir_fd=fd)
            except OSError: pass
    finally: os.close(fd)
    return out
def tb_has_work(c):
    """Cheap: True when the inbox has a name that is not a fresh temporary file, or a queue.json has a pending or interrupted run."""
    try:
        with os.scandir(c["request_dir"]) as it:
            if any(not e.name.startswith(".") for e in it): return True
    except OSError: pass
    for repo in c["repos"]:
        if not TB_REPO_RE.fullmatch(str(repo)): continue
        q = tb_queue_load(repo, c["root"])
        if q["pending"] or q["running"]: return True
    return False
def tb_queue_path(repo, root=None):
    if not TB_REPO_RE.fullmatch(str(repo)): raise ValueError(f"bad trunk baseline repo {repo!r}")
    return os.path.join(root or tb_cfg()["root"], repo, "queue.json")
def _tb_req_entry(x):
    """A pending/running/ended/dropped record from queue.json, cleaned: None unless its SHA is a full SHA."""
    if not isinstance(x, dict) or not TB_SHA_RE.fullmatch(str(x.get("sha", ""))): return None
    def ints(k, d=0):
        try: return int(x.get(k, d))
        except Exception: return d
    def ids(k): return sorted({s for s in x.get(k, []) if isinstance(s, str) and TB_ID_RE.fullmatch(s)}) if isinstance(x.get(k), list) else []
    e = {"sha": x["sha"], "by": ids("by"), "gates": ids("gates"), "exact": x.get("exact") is not False, "first": ints("first"),
         "last": ints("last"), "tries": ints("tries"), "at": ints("at"), "since": ints("since")}
    for k in ("outcome", "why"):
        if isinstance(x.get(k), str): e[k] = x[k][:300]
    if TB_SHA_RE.fullmatch(str(x.get("for", ""))): e["for"] = x["for"]
    if isinstance(x.get("behind"), int): e["behind"] = x["behind"]
    return e
def tb_queue_load(repo, root=None):
    """queue.json of the repo, cleaned (a missing or unreadable file is an empty queue): {repo, pending (run order, newest SHA
    first), running, ended {sha: record}, dropped {sha: record with `for`, the newer SHA}, eta_s, trunk, updated}."""
    q = {"repo": repo, "pending": [], "running": None, "ended": {}, "dropped": {}, "eta_s": 0, "trunk": "", "updated": 0}
    try:
        with open(tb_queue_path(repo, root), encoding="utf-8") as f: d = json.load(f)
    except (OSError, ValueError): return q
    if not isinstance(d, dict): return q
    q["pending"] = [e for e in map(_tb_req_entry, d.get("pending") if isinstance(d.get("pending"), list) else []) if e]
    q["running"] = _tb_req_entry(d.get("running"))
    for k in ("ended", "dropped"):
        src = d.get(k) if isinstance(d.get(k), dict) else {}
        q[k] = {s: e for s, e in ((s, _tb_req_entry(v)) for s, v in src.items()) if e and e["sha"] == s and (k != "dropped" or "for" in e)}
    for k in ("eta_s", "updated"):
        if isinstance(d.get(k), int): q[k] = d[k]
    if TB_SHA_RE.fullmatch(str(d.get("trunk", ""))): q["trunk"] = d["trunk"]
    return q
def tb_queue_save(repo, q, root=None):
    """Written beside and renamed in (0644; the folder 0755, as tb_publish makes it); the oldest ended and dropped records beyond
    TB_KEEP_RECORDS are dropped."""
    path = tb_queue_path(repo, root); d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True); os.chmod(d, 0o755)
    for k in ("ended", "dropped"):
        if len(q[k]) > TB_KEEP_RECORDS:
            q[k] = dict(sorted(q[k].items(), key=lambda kv: -kv[1].get("at", 0))[:TB_KEEP_RECORDS])
    q["updated"] = int(time.time())
    _tb_write(d, "queue.json", json.dumps(q, indent=1, sort_keys=True) + "\n")
def tb_final(e, ttl, now):
    """True when an ended record answers the request by itself: a failure (setup-failed, timeout, withheld, refused, ...) less than
    ttl old. "published" is answered by its folder, "expired" never: a new request runs again."""
    return bool(e) and e.get("outcome") not in ("published", "expired") and now - e.get("at", 0) < ttl
def tb_can_answer(repo, q, sha, c, now):
    """True while `sha` can still answer a request: published (its folder), running, pending, or ended with a final answer."""
    if tb_ready(repo, sha, c["root"]) or (q["running"] and q["running"]["sha"] == sha): return True
    return any(p["sha"] == sha for p in q["pending"]) or tb_final(q["ended"].get(sha), c["request_ttl_s"], now)
def tb_drop_target(repo, q, sha, c, now):
    """The newer SHA that stands in for dropped `sha` (the `for` chain followed), or None when sha is not dropped or the chain ends
    at a SHA that can no longer answer (it failed longer than request_ttl_s ago, expired, or its folder was pruned)."""
    target, seen = sha, set()
    while target in q["dropped"] and target not in seen and len(seen) < 50:
        seen.add(target); target = q["dropped"][target]["for"]
    return target if target != sha and tb_can_answer(repo, q, target, c, now) else None
def tb_queue_merge(repo, q, reqs, now, c):
    """Fold inbox requests into the queue. One pending record per SHA: requesters and gates are joined; it is exact as soon as any one
    requester did not accept a newer SHA. A SHA with a final answer (tb_final) or a published folder is not queued again; a
    dropped SHA is queued again by an exact request (exact-SHA guarantee), or by any request once its stand-in cannot answer
    (tb_drop_target). Returns True when the queue changed."""
    changed = False
    for r in reqs:
        sha = r["sha"]; changed = True
        run = q["running"]
        if run and run["sha"] == sha:
            run["by"] = sorted(set(run["by"]) | {r["by"]}); run["gates"] = sorted(set(run["gates"]) | {r["gate"]}); continue
        e = q["ended"].get(sha)
        if e and (tb_final(e, c["request_ttl_s"], now) or (e.get("outcome") == "published" and tb_ready(repo, sha, c["root"]))):
            e["by"] = sorted(set(e["by"]) | {r["by"]}); continue
        q["ended"].pop(sha, None)
        dr = q["dropped"].get(sha)
        if dr and r["newer"] and tb_drop_target(repo, q, sha, c, now):   # a stand-in that cannot answer any more: queue the SHA again
            dr["by"] = sorted(set(dr["by"]) | {r["by"]}); continue
        q["dropped"].pop(sha, None)
        p = next((x for x in q["pending"] if x["sha"] == sha), None)
        if not p:
            p = {"sha": sha, "by": [], "gates": [], "exact": False, "first": r["at"], "last": r["at"], "tries": 0}; q["pending"].append(p)
        p["by"] = sorted(set(p["by"]) | {r["by"]}); p["gates"] = sorted(set(p["gates"]) | {r["gate"]})
        p["exact"] = p["exact"] or not r["newer"]; p["first"] = min(p["first"], r["at"]); p["last"] = max(p["last"], r["at"])
    return changed
def tb_behind(rpath, sha, tip):
    """How many commits `sha` is behind the trunk tip (0 = the tip), or None when it is not a commit on the trunk (an unknown
    object, or one the tip does not contain). Raises when git fails otherwise."""
    if sha == tip: return 0
    r = git(rpath, "merge-base", "--is-ancestor", sha, tip)
    if r.returncode in (1, 128): return None
    if r.returncode != 0: raise RuntimeError(f"git merge-base rc {r.returncode}: {' '.join(r.stderr.split())[:160]}")
    n = git(rpath, "rev-list", "--count", f"{sha}..{tip}")
    if n.returncode != 0 or not n.stdout.strip().isdigit(): raise RuntimeError(f"git rev-list --count rc {n.returncode}")
    return int(n.stdout.strip())
def tb_done_shas(repo, root):
    base = os.path.join(root, repo)
    try: names = os.listdir(base)
    except OSError: return []
    return sorted(s for s in names if TB_SHA_RE.fullmatch(s) and tb_ready(repo, s, root))
def _tb_end(repo, q, p, outcome, why, now):
    q["ended"][p["sha"]] = {"sha": p["sha"], "outcome": outcome, "why": why, "at": int(now), "by": p["by"], "gates": p["gates"],
                            "tries": p.get("tries", 0)}
    if outcome != "published" or why:
        log(f"trunk baseline {repo} at {p['sha'][:12]}: request {outcome}{': ' + why if why else ''} (requested by {', '.join(p['by']) or '-'}; queue-50)")
def tb_queue_order(repo, q, tip, rpath, c, now):
    """Put the pending requests in run order against the trunk tip just fetched: newest SHA first (fewest commits behind the tip).
    Ends a request whose SHA is published already, not asked for in request_ttl_s (expired), not on the trunk or more than
    max_behind commits behind it (refused). A request whose every requester accepted a newer SHA is dropped when a newer trunk
    SHA is pending or published: its record points at that SHA (`for`). An exact request is never dropped."""
    keep = []; trunk = REPOS[repo].get("trunk") or "main"
    for p in q["pending"]:
        if tb_ready(repo, p["sha"], c["root"]): _tb_end(repo, q, p, "published", "", now); continue
        if now - p["last"] >= c["request_ttl_s"]:
            _tb_end(repo, q, p, "expired", f"not asked for in {c['request_ttl_s']} s (trunk_baseline.request_ttl_s)", now); continue
        b = tb_behind(rpath, p["sha"], tip)
        if b is None: _tb_end(repo, q, p, "refused", f"not a commit on origin/{trunk}", now); continue
        if b > c["max_behind"]:
            _tb_end(repo, q, p, "refused", f"{b} commits behind origin/{trunk} (trunk_baseline.max_behind {c['max_behind']})", now); continue
        p["behind"] = b; keep.append(p)
    keep.sort(key=lambda p: (p["behind"], p["first"], p["sha"]))
    if any(not p["exact"] for p in keep):
        cands = [(p["behind"], p["sha"]) for p in keep]
        for s in tb_done_shas(repo, c["root"]):
            b = tb_behind(rpath, s, tip)
            if b is not None: cands.append((b, s))
        best = min(cands)
        for p in [p for p in keep if not p["exact"] and best[0] < p["behind"]]:
            keep.remove(p)
            q["dropped"][p["sha"]] = {"sha": p["sha"], "for": best[1], "at": int(now), "by": p["by"], "gates": p["gates"], "behind": p["behind"]}
            log(f"trunk baseline {repo} at {p['sha'][:12]}: request dropped for the newer trunk SHA {best[1][:12]} "
                f"(every requester accepted a newer SHA: {', '.join(p['by'])}; queue-50)")
    q["pending"] = keep; q["trunk"] = tip
def tb_runs_rows(root):
    """The rows of <root>/runs.tsv as dicts (TB_RUNS_COLS); [] when there is none."""
    try:
        with open(os.path.join(root, "runs.tsv"), encoding="utf-8") as f: lines = f.read().splitlines()
    except OSError: return []
    return [dict(zip(TB_RUNS_COLS, ln.split("\t"))) for ln in lines[1:] if ln.count("\t") == len(TB_RUNS_COLS) - 1]
def tb_runs_append(root, row):
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "runs.tsv"); new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new: f.write("\t".join(TB_RUNS_COLS) + "\n")
        f.write("\t".join(str(row.get(k, "")).replace("\t", " ").replace("\n", " ") for k in TB_RUNS_COLS) + "\n")
    if new: os.chmod(path, 0o644)
def tb_eta_s(repo, c):
    """Seconds one run takes: the median of the repo's last 5 published runs in runs.tsv, else eta_default_s (1800)."""
    secs = [int(r["seconds"]) for r in tb_runs_rows(c["root"]) if r["repo"] == repo and r["outcome"] == "published" and r["seconds"].isdigit()][-5:]
    return sorted(secs)[len(secs) // 2] if secs else c["eta_default_s"]
def tb_run_one(repo, sha, by, gates, mode):
    """tb_compute with the queue-50 record: one log line (outcome, seconds, mode, requester ids, failed gates) and one runs.tsv row,
    whatever the outcome, an exception included (which is raised again). Returns tb_compute's outcome."""
    c = tb_cfg(); started = time.time(); outcome = "error"
    try:
        outcome = tb_compute(repo, sha); return outcome
    finally:
        secs = int(time.time() - started); who = ",".join(by) or "-"
        try: tb_runs_append(c["root"], {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "repo": repo, "sha": sha,
                                        "outcome": outcome, "seconds": secs, "mode": mode, "requested_by": who, "gates": ",".join(gates) or "-"})
        except OSError as e: log(f"trunk baseline {repo}: runs.tsv not written: {type(e).__name__}")
        log(f"trunk baseline {repo} at {sha[:12]}: {outcome} in {secs} s; mode {mode}; requested by {who.replace(',', ', ')}"
            + (f" (failed gate(s) on their branch: {', '.join(gates)})" if gates else "") + " (queue-50)")
def tb_demand_pass(c):
    """mode on-demand: take the inbox; per repo, while requests are pending: fetch the trunk, order them (tb_queue_order), run the
    first (newest SHA), record the outcome, take the inbox again. A failed run (not "withheld") is tried again up to max_attempts.
    A run left "running" by a runner that stopped is queued once more. queue.json is saved before each run and when the repo is done,
    an error included, so no request is lost."""
    reqs = tb_inbox_take(c)
    for repo in c["repos"]:
        if repo not in REPOS or not TB_REPO_RE.fullmatch(repo): continue
        q = tb_queue_load(repo, c["root"]); ran = False; mine = reqs.pop(repo, [])
        if not (mine or q["pending"] or q["running"]): continue   # no request: no fetch, no run, no write
        try:
            if q["running"]:
                p = q["running"]; q["running"] = None
                log(f"trunk baseline {repo} at {p['sha'][:12]}: the run was interrupted (runner stopped); queued again (try {p['tries']} of {c['max_attempts']})")
                if p["tries"] < c["max_attempts"]: q["pending"].insert(0, p)
                else: _tb_end(repo, q, p, "error", "interrupted on its last try", time.time())
            tb_queue_merge(repo, q, mine, time.time(), c)
            while q["pending"]:
                tip = tb_trunk_sha(repo)
                if not tip: raise RuntimeError(f"origin/{REPOS[repo].get('trunk') or 'main'} has no readable SHA")
                tb_queue_order(repo, q, tip, tb_repo_path(repo), c, time.time())
                q["eta_s"] = tb_eta_s(repo, c)
                if not q["pending"]: break
                p = q["pending"].pop(0); p["tries"] += 1; q["running"] = dict(p, since=int(time.time()))
                tb_queue_save(repo, q, c["root"])
                try: outcome, why = tb_run_one(repo, p["sha"], p["by"], p["gates"], "on-demand"), ""
                except Exception as e: outcome, why = "error", f"{type(e).__name__}: {str(e)[:160]}"
                q["running"] = None; ran = True
                if outcome == "published": _tb_end(repo, q, p, "published", "", time.time())
                elif outcome != "withheld" and p["tries"] < c["max_attempts"]: q["pending"].append(p)
                else: _tb_end(repo, q, p, outcome, f"{why or TB_OUTCOME_WHY.get(outcome, outcome)}; nothing published after try {p['tries']} "
                                                   f"of {c['max_attempts']}", time.time())
                for r, l in tb_inbox_take(c).items(): reqs.setdefault(r, []).extend(l)
                tb_queue_merge(repo, q, reqs.pop(repo, []), time.time(), c)
            _tb["err"].pop(repo, None)
            if ran: tb_prune(repo)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:200]}"
            if _tb["err"].get(repo) != msg: log(f"trunk baseline {repo}: {msg} (requests kept; tries again in {c['poll_seconds']} s)")
            _tb["err"][repo] = msg
        finally:
            try: tb_queue_save(repo, q, c["root"])
            except OSError as e: log(f"trunk baseline {repo}: queue.json not written: {type(e).__name__}: {str(e)[:120]}")
    for repo, l in reqs.items():   # taken while another repo ran: kept for the next pass
        if not l: continue
        q = tb_queue_load(repo, c["root"]); tb_queue_merge(repo, q, l, time.time(), c)
        try: tb_queue_save(repo, q, c["root"])
        except OSError as e: log(f"trunk baseline {repo}: queue.json not written: {type(e).__name__}: {str(e)[:120]}")
def tb_status_line(now=None):
    """The STATUS.md line (queue-50): mode, today's runs (the host's local date, from runs.tsv), published, minutes, requesters,
    and the requests pending now."""
    c = tb_cfg(); now = now or time.time()
    if not c["enabled"]: return "- Trunk baseline: off (trunk_baseline.enabled)"
    today = datetime.datetime.fromtimestamp(now).astimezone().date().isoformat()
    rows = [r for r in tb_runs_rows(c["root"]) if r["at"][:10] == today]
    who = {x for r in rows for x in r["requested_by"].split(",") if x and x != "-"}
    secs = sum(int(r["seconds"]) for r in rows if r["seconds"].isdigit())
    pend = run = 0
    for repo in c["repos"]:
        if not TB_REPO_RE.fullmatch(str(repo)): continue
        q = tb_queue_load(repo, c["root"]); pend += len(q["pending"]); run += 1 if q["running"] else 0
    mode = c["mode"] if str(c["mode_raw"]).strip().lower() == c["mode"] else f"{c['mode']} (unknown mode {str(c['mode_raw'])[:20]!r} read as {c['mode']})"
    return (f"- Trunk baseline (queue-50): mode {mode}; today {len(rows)} run(s), {sum(r['outcome'] == 'published' for r in rows)} published, "
            f"{secs // 60} min, {len(who)} requester(s); now {run} running, {pend} request(s) pending")

# ---------- verified tree cache (queue-51, T3 t321 10x plan; load t320) ----------
# The same full check (BLOOM `npm run check`, ~25-30 min here) used to run on the same tree 3-5 times per item: the implementer at
# the end, each reviewer, each fix round. The runner now runs it once per key, in the bark-agent sandbox (unit bqv-verify-<id>, a
# fresh detached worktree in the unit's private tmp, like the trunk baseline), and publishes the result read-only for agents under
# <root>/<repo>/<key>/: check.txt, gate-summary.json, exit-code, inputs.json, and `done` written last.
#   key = sha256 of (repo, HEAD commit, HEAD^{tree}, base, node major, command, settings verified_cache.version)
# The commit is in the key because gates read history, not only the tree (BLOOM gate 11 commit scope reads each commit's subject,
# trailers and files; the secret scan reads every commit's blobs): same tree, other commits = another key (review fix round 1).
# base is the SHA refs/remotes/origin/<trunk> points at when the key is computed: what an unpinned run resolves origin/main to at
# that moment, and what CI pins (the PR base tip). It is exported as BARK_BASE_REF and BARK_COMMIT_SCOPE_BASE for every step;
# command is install && build && check (a fresh `npm ci` and `npm run build` each time, as CI does before the check).
# One check per head (review fix round 2): origin/<trunk> moves every ~20 min and a check takes ~28 min, so a result is pinned to
# the base read when its check started, as CI pins the PR base when its run starts. A published (or running) result for the same
# commit and tree stays the head's result while that base is still on origin/<trunk> and at or after the head's fork point
# (vc_find, vc_base_ok); a moved tip never cancels, repeats or discards the head's check.
# A folder without `done`, or one that is not owned by the runner and closed to writes by others, is never a result. Publish
# rules are the baseline's: the worktree must still be the commit and clean after the run, and secret-shaped output is withheld.
# Status of a key that is queued, running or was not published: <root>/<repo>/status/<key>.json (runner-written, 0644).
# Consumers: the review prompt gets a runner note naming the folder (vc_review_note); implement and fix prompts tell the agent to
# read `bqueue verified <id>` for its final full check (vc_agent_note). Everything fails closed to the old flow: a dirty worktree,
# a HEAD that is not the key's, a missing or untrusted folder means the agent runs the check itself.
# History-aware reuse (PR-BQ-B): the commit stays in the key. A new commit id with no check of its own may also use a green result of
# another commit when tree, base, node, command, version and everything the gates read from base..HEAD are the same: each commit's
# subject, trailers and whole message, identities, tree, parents, changed paths, modes and blob SHAs (vc_history_digest), as after an
# amend or re-commit with the same content. That equality is a second hash, vc_history_key, stored with the result when it is
# published; readers are told which commit the check ran on. verified_cache.history_reuse is true or false; without it, it is on
# only while build_cache.enabled is.
# Off switch: settings verified_cache.enabled = false. Invalidate everything: bump verified_cache.version.
VC_ROOT = "/srv/bark-queue/verified"
VC_REPOS = {"BLOOM": {"install": "npm ci --no-audit --no-fund", "build": "npm run build", "check": "npm run check",
                      "summary": "dist/gate-summary.json"}}
VC_NODE_PATH = "/usr/local/bin:/usr/bin:/bin"   # the sandbox's PATH without /home/bark/.local/bin (only claude is bound there)
VC_KEY_RE = re.compile(r"[0-9a-f]{64}")
VC_REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
VC_SUMMARY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]*")
# TCW: environment the runner may set for the check steps (verified_cache.env); whole numbers only. BLOOM reads both and refuses
# out-of-range values itself (check-all.mjs gateJobs 1..16, test-concurrency.mjs 1..8).
VC_ENV_KEYS = ("BARK_GATE_JOBS", "BARK_TEST_CONCURRENCY")
VC_ENV_VAL_RE = re.compile(r"[1-9][0-9]?")
def vc_cfg():
    """settings.verified_cache with its defaults. Only false (or 0, "false", "off", "no") switches it off. repos: {repo: {install,
    build, check, summary}}; a repo without all three commands is left out (no cache, old flow)."""
    c = SETTINGS.get("verified_cache")
    c = c if isinstance(c, dict) else {}
    def num(k, d):
        try: return max(1, int(c.get(k, d)))
        except Exception: return d
    repos = {}
    for r, v in (c.get("repos") if isinstance(c.get("repos"), dict) else VC_REPOS).items():
        if not (isinstance(v, dict) and TB_REPO_RE.fullmatch(str(r)) and all(isinstance(v.get(k), str) and v[k].strip() for k in ("install", "build", "check"))): continue
        s = v.get("summary")
        repos[r] = {"install": v["install"].strip(), "build": v["build"].strip(), "check": v["check"].strip(),
                    "summary": s if isinstance(s, str) and VC_SUMMARY_RE.fullmatch(s) and ".." not in s.split("/") else None}
    def opt_int(k, lo, hi):   # TCW: an optional whole number in [lo, hi]; anything else (absent, bool, text) is None = today's behaviour
        v = c.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None
    env = {k: str(v) for k, v in (c.get("env") if isinstance(c.get("env"), dict) else {}).items()
           if k in VC_ENV_KEYS and not isinstance(v, bool) and VC_ENV_VAL_RE.fullmatch(str(v))}
    version = str(c.get("version", 1))
    # TCW: env is part of what the check ran with, so it is part of the key (through the version): another env never reads a result
    # made without it. No env (the default) keeps the version, so every published key stays valid.
    if env: version += "+env:" + ",".join(f"{k}={env[k]}" for k in sorted(env))
    return {"enabled": c.get("enabled", True) not in (False, 0, "false", "off", "no"), "version": version,
            "keep": num("keep", 200), "root": str(c.get("root") or VC_ROOT), "repos": repos,
            "timeout_s": num("timeout_s", SETTINGS.get("later_gates_timeout_s", 5400)), "settle_s": num("settle_s", 60),
            "poll_s": num("poll_s", 20), "max_running": num("max_running", 4), "max_attempts": num("max_attempts", 2),
            "node": str(c.get("node") or ""), "history_reuse": c["history_reuse"] is True if "history_reuse" in c else bc_cfg()["enabled"],
            # TCW (25 Dec 2026, agent-wait audit). Defaults: the first three on (low risk), the rest today's behaviour.
            "order": "any" if c.get("order") == "any" else "fifo",           # check slots: first queued, first run ("any": the old free-for-all)
            "review_wait_from_start": c.get("review_wait_from_start", True) is not False,   # the review's wait clock starts when the check runs
            "green_answers_point4": c.get("green_answers_point4") is True,                  # a green check answers review point 4 (owner call on P12: off until Charlie turns it on)
            "handoff": c.get("handoff") is True,                               # implement/fix agents end after their commit; no live wait
            "handoff_fixes": opt_int("handoff_fixes", 0, 3) if opt_int("handoff_fixes", 0, 3) is not None else 1,
            "cpus": opt_int("cpus", 0, 256),                                   # None: agent_cpus as before; 0: no pin; n: n CPUs per check slot
            "cpu_weight": opt_int("cpu_weight", 1, 10000), "nice": opt_int("nice", 0, 19), "env": env}
def vc_command(rc):
    """The whole command one key stands for: install && build && check (each step also runs on its own, pinned to the base)."""
    return f"{rc['install']} && {rc['build']} && {rc['check']}"
def vc_key(repo, commit, tree, base, node, command, version):
    """sha256 over the inputs that decide the check's verdict. Refuses anything malformed (no key, no reuse)."""
    import hashlib
    if not (TB_REPO_RE.fullmatch(str(repo)) and TB_SHA_RE.fullmatch(str(commit)) and TB_SHA_RE.fullmatch(str(tree)) and TB_SHA_RE.fullmatch(str(base))
            and re.fullmatch(r"\d{1,3}", str(node)) and isinstance(command, str) and command.strip()):
        raise ValueError(f"bad verified-cache key inputs {repo!r} {commit!r} {tree!r} {base!r} {node!r}")
    blob = json.dumps({"repo": repo, "commit": commit, "tree": tree, "base": base, "node": int(node), "command": command, "version": str(version)},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()
def vc_history_key(repo, tree, base, node, command, version, digest):
    """PR-BQ-B: vc_key with the commit id replaced by vc_history_digest of base..commit. Never a folder name, only compared."""
    if not VC_KEY_RE.fullmatch(str(digest)): raise ValueError(f"bad history digest {digest!r}")
    return hashlib.sha256(f"history\0{digest}\0{vc_key(repo, '0' * 40, tree, base, node, command, version)}".encode()).hexdigest()
VC_HISTORY_MAX = 200
def vc_history_digest(wt, base, head):
    """sha256 over what a gate can read from the commits of base..head besides their ids and dates, in topological order: message,
    author and committer, tree, parents (a parent inside the range by its place, one outside by its id) and, against each parent, the
    changed paths with modes and blob SHAs. "" (no reuse) when the range is empty, longer than VC_HISTORY_MAX or unreadable, and when
    a message or a changed line names one of its commits (7 hex digits or more): a gate may look that id up, and it differs."""
    if not (TB_SHA_RE.fullmatch(str(base)) and TB_SHA_RE.fullmatch(str(head))): return ""
    rng = [f"{base}..{head}"]
    def out(*a):
        r = _vc_git_raw(wt, *a)
        if r.returncode != 0: raise ValueError(f"git {a[0]} failed")
        return r.stdout
    try:
        rows = [x.split() for x in out("rev-list", "--topo-order", "--parents", f"--max-count={VC_HISTORY_MAX + 1}", *rng).decode("ascii").splitlines()]
        if not rows or len(rows) > VC_HISTORY_MAX: return ""
        place = {r[0]: f"#{i}" for i, r in enumerate(rows)}
        log_ = ["log", "--topo-order", "--no-show-signature", "--no-notes", "--no-color", "--encoding=UTF-8"]
        short = [s[:7] for s in place]
        text = out(*log_, "--no-patch", "--format=%B", *rng).lower()
        if any(s.encode() in text for s in short): return ""
        if out(*log_, "-m", "--text", "--no-ext-diff", "--no-textconv", "-i", "-G" + "|".join(short), "--format=%H", "--name-only", *rng).strip(): return ""
        h = hashlib.sha256(json.dumps([[place.get(p, p) for p in r[1:]] for r in rows]).encode())
        h.update(out(*log_, "-m", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff", "-z", "--format=%x00%T%x00%an%x00%ae%x00%cn%x00%ce%x00%e%x00%B%x00", *rng))
        return h.hexdigest()
    except (OSError, ValueError, subprocess.SubprocessError): return ""
def vc_own_history_key(inp, wt):
    """The history key of a checkout at inp's commit, or None (switched off, or no digest)."""
    d = vc_history_digest(wt, inp["base"], inp["head"]) if vc_cfg()["history_reuse"] else ""
    return vc_history_key(inp["repo"], inp["tree"], inp["base"], inp["node"], inp["command"], inp["version"], d) if d else None
def vc_dir(repo, key, root=None):
    if not TB_REPO_RE.fullmatch(str(repo)) or not VC_KEY_RE.fullmatch(str(key)): raise ValueError(f"bad verified-cache key {repo!r} {key!r}")
    return os.path.join(root or vc_cfg()["root"], repo, key)
def vc_status_path(repo, key, root=None):
    return os.path.join(os.path.dirname(vc_dir(repo, key, root)), "status", key + ".json")
_vc_node = {}
def vc_node_major(cfg=None):
    """Major version of the node the sandbox runs (cached 5 min); None when it cannot be read."""
    cfg = cfg or vc_cfg()
    path = cfg["node"] or shutil.which("node", path=VC_NODE_PATH) or ""
    hit = _vc_node.get(path)
    if hit and time.time() - hit[1] < 300: return hit[0]
    try: out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30, cwd="/").stdout.strip() if path else ""
    except Exception: out = ""
    m = re.fullmatch(r"v(\d{1,3})\.\d+\.\d+\S*", out)
    major = int(m.group(1)) if m else None
    if major is not None: _vc_node[path] = (major, time.time())
    return major
def _vc_as_agent():
    import pwd
    try: return pwd.getpwuid(os.geteuid()).pw_name == AGENT_USER
    except Exception: return False
def _vc_git(wt, *a):
    """git in a worktree: through git() (as bark-agent for agent paths), or directly when already bark-agent (`bqueue verified`
    inside the sandbox, where sudo is not allowed)."""
    if _vc_as_agent(): return subprocess.run(["git", "-C", wt] + list(a), capture_output=True, text=True, timeout=120)
    return git(wt, *a)
def _vc_git_raw(wt, *a):
    """_vc_git as bytes and without replace refs (build_cache.git_raw)."""
    if _vc_as_agent(): return subprocess.run(["git", "--no-replace-objects", "-C", wt] + list(a), capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    return git_raw(wt, *a)
def vc_inputs(repo, wt, trunk, cfg=None):
    """(inputs, "") for the worktree's current HEAD, or (None, why). No inputs, so no reuse, for: the cache off or the repo not
    configured; untracked files that are not ignored or uncommitted changes (a dirty tree is never the commit); a HEAD, tree or
    origin/<trunk> that cannot be read; an unknown node version. `--no-optional-locks`: never takes the index lock an agent may
    need. base = the SHA refs/remotes/origin/<trunk> points at now (what an unpinned run resolves the base to), not the fork point."""
    cfg = cfg or vc_cfg()
    if not cfg["enabled"]: return None, "settings verified_cache.enabled is false"
    rc = cfg["repos"].get(repo)
    if not rc: return None, f"no verified_cache command for repo {repo}"
    if not wt or not os.path.isdir(wt): return None, f"no worktree {wt}"
    if not VC_REF_RE.fullmatch(str(trunk)) or ".." in str(trunk): return None, f"bad trunk name {trunk!r}"
    st = _vc_git(wt, "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal")
    if st.returncode != 0: return None, "git status failed"
    if st.stdout.strip(): return None, "the worktree has uncommitted or untracked files"
    head = _vc_git(wt, "rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.strip()
    tree = _vc_git(wt, "rev-parse", "--verify", "-q", "HEAD^{tree}").stdout.strip()
    base = _vc_git(wt, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{trunk}^{{commit}}").stdout.strip()
    if not (TB_SHA_RE.fullmatch(head) and TB_SHA_RE.fullmatch(tree)): return None, "HEAD not readable"
    if not TB_SHA_RE.fullmatch(base): return None, f"origin/{trunk} not readable"
    node = vc_node_major(cfg)
    if node is None: return None, "node version not readable"
    command = vc_command(rc)
    return {"repo": repo, "trunk": trunk, "head": head, "tree": tree, "base": base, "node": node, "command": command,
            "version": cfg["version"], "key": vc_key(repo, head, tree, base, node, command, cfg["version"])}, ""
def vc_owner_uid():
    """The runner's user: the owner of the queue home (bark live; the test user in tests). Only its files count as results."""
    try: return os.stat(HOME).st_uid
    except OSError: return None
def _vc_closed(st, uid, kind):
    return kind(st.st_mode) and not stat.S_ISLNK(st.st_mode) and st.st_uid == uid and not st.st_mode & 0o022
def vc_trusted(d, root, entries=True):
    """True when every folder from the root down to d is a real folder owned by the runner and writable by nobody else, and (with
    entries) every entry in d is such a regular file: what bark-agent or bark-ci could have written or replaced is never a result."""
    uid = vc_owner_uid(); root = os.path.abspath(root); d = os.path.abspath(d)
    if uid is None or not path_inside(d, root): return False
    rel = os.path.relpath(d, root); cur = root; parts = [root]
    for p in ([] if rel == "." else rel.split(os.sep)): cur = os.path.join(cur, p); parts.append(cur)
    try:
        if not all(_vc_closed(os.lstat(p), uid, stat.S_ISDIR) for p in parts): return False
        return not entries or all(_vc_closed(os.lstat(os.path.join(d, n)), uid, stat.S_ISREG) for n in os.listdir(d))
    except OSError: return False
def vc_ready(repo, key, root=None):
    try:
        d = vc_dir(repo, key, root)
        return os.path.isfile(os.path.join(d, "done")) and vc_trusted(d, root or vc_cfg()["root"])
    except ValueError: return False
def vc_status(repo, key, root=None):
    """The key's status record ({state, why, item, head, at, ...}) or None (none, unreadable, or not the runner's own file)."""
    try:
        p = vc_status_path(repo, key, root)
        if not _vc_closed(os.lstat(p), vc_owner_uid(), stat.S_ISREG) or not vc_trusted(os.path.dirname(p), root or vc_cfg()["root"], entries=False): return None
        d = json.load(open(p, encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError): return None
def _vc_mkdirs(root, *parts):
    """root/parts... as folders of mode 0755 (created by the runner, so owned by it)."""
    cur = root; os.makedirs(cur, exist_ok=True); os.chmod(cur, 0o755)
    for p in parts:
        cur = os.path.join(cur, p)
        if os.path.islink(cur): os.unlink(cur)
        os.makedirs(cur, exist_ok=True); os.chmod(cur, 0o755)
    return cur
def vc_set_status(repo, key, state, root=None, **info):
    root = root or vc_cfg()["root"]
    try:
        d = _vc_mkdirs(root, repo, "status")
        _tb_write(d, key + ".json", json.dumps(dict(info, state=state, key=key, at=datetime.datetime.now().astimezone().isoformat(timespec="seconds")),
                                               indent=1, sort_keys=True) + "\n")
    except OSError as e: log(f"verified cache {repo} {key[:12]}: status not written ({str(e)[:120]})")
def vc_publish(repo, key, outputs, meta, root=None):
    """Publish one result like tb_publish: a leftover folder for the key (no `done`) goes first, then the files, then `done`."""
    root = root or vc_cfg()["root"]
    d = vc_dir(repo, key, root); _vc_mkdirs(root, repo)
    if os.path.islink(d): os.unlink(d)
    elif os.path.lexists(d): shutil.rmtree(d)
    os.makedirs(d); os.chmod(d, 0o755)
    for name, text in outputs.items(): _tb_write(d, name, text)
    _tb_write(d, "inputs.json", json.dumps(meta, indent=2, sort_keys=True) + "\n")
    _tb_write(d, "done", f"{key}\n{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}\n")
    return d
def vc_prune(repo, root=None, keep=None):
    """Keep the newest `keep` (settings verified_cache.keep, 200) key folders of the repo by the time of `done`; remove the rest,
    and status files of keys that have no folder and no running thread once they are older than two check time-outs. Only
    64-hex names are ever removed. Returns the removed keys."""
    c = vc_cfg(); root = root or c["root"]; keep = keep or c["keep"]
    base = os.path.join(root, repo)
    if not TB_REPO_RE.fullmatch(str(repo)) or not os.path.isdir(base) or os.path.islink(base): return []
    def when(k):
        try: return os.path.getmtime(os.path.join(base, k, "done"))
        except OSError:
            try: return os.lstat(os.path.join(base, k)).st_mtime
            except OSError: return 0
    keys = sorted((k for k in os.listdir(base) if VC_KEY_RE.fullmatch(k)), key=lambda k: (when(k), k), reverse=True)
    gone = []
    for k in keys[keep:]:
        p = os.path.join(base, k)
        try:
            if os.path.islink(p) or not os.path.isdir(p): os.unlink(p)
            else: shutil.rmtree(p)
            gone.append(k)
        except OSError as e: log(f"verified cache {repo}: could not remove {k[:12]}: {str(e)[:120]}")
    sdir_ = os.path.join(base, "status"); kept = set(keys[:keep])
    try: names = os.listdir(sdir_) if os.path.isdir(sdir_) and not os.path.islink(sdir_) else []
    except OSError: names = []
    for n in names:
        k = n[:-5] if n.endswith(".json") else ""
        th = _vc["threads"].get(k)
        if not VC_KEY_RE.fullmatch(k) or k in kept or (th and th.is_alive()): continue
        try:
            if time.time() - os.lstat(os.path.join(sdir_, n)).st_mtime > 2 * c["timeout_s"]: os.unlink(os.path.join(sdir_, n))
        except OSError: pass
    return gone
VC_STALE_MARGIN_S = 900
def vc_pending(s, cfg=None):
    """True when status record s says a check is queued or running and it can still be live: a `running` record older than the
    check time-out plus a margin is left from a runner that died (a live run always ends with a final status by then)."""
    if not isinstance(s, dict) or s.get("state") not in ("queued", "running"): return False
    if s["state"] == "queued": return True   # a dead runner's queued records are removed at runner start (vc_sweep_stale)
    try: at = datetime.datetime.fromisoformat(str(s.get("at"))).timestamp()
    except ValueError: return False
    return time.time() - at <= (cfg or vc_cfg())["timeout_s"] + VC_STALE_MARGIN_S
def vc_sweep_stale(root=None):
    """On runner start (kill_leftover_agents has stopped every bqv-verify-* unit): a `queued` or `running` status left by the
    previous runner is removed, so `bqueue verified` no longer reports it as running; the key then has no check, and the resumed
    agent's watch or the review round starts it again. Only 64-hex names in a trusted status folder. Returns the removed keys."""
    c = vc_cfg(); root = root or c["root"]; gone = []
    try: repos = [r for r in os.listdir(root) if TB_REPO_RE.fullmatch(r)] if os.path.isdir(root) and not os.path.islink(root) else []
    except OSError: repos = []
    for repo in repos:
        sdir_ = os.path.join(root, repo, "status")
        if not os.path.isdir(sdir_) or not vc_trusted(sdir_, root, entries=False): continue
        mine = []
        for n in os.listdir(sdir_):
            k = n[:-5] if n.endswith(".json") else ""
            if not VC_KEY_RE.fullmatch(k): continue
            if (vc_status(repo, k, root) or {}).get("state") in ("queued", "running"):
                try: os.unlink(os.path.join(sdir_, n)); mine.append(k)
                except OSError: pass
        if mine: log(f"verified cache {repo}: removed {len(mine)} queued/running status file(s) left by the previous runner (queue-51)")
        gone += mine
    return gone
def vc_base_ok(wt, trunk, head, base):
    """True when `base` (the origin/<trunk> tip a check of `head` was pinned to when it started) still counts for that head: it is
    on the current origin/<trunk> (the trunk was not rewritten since) and at or after the head's fork point (the merge base of head
    and origin/<trunk>), so it is never older than what the branch is built on."""
    if not (TB_SHA_RE.fullmatch(str(base)) and TB_SHA_RE.fullmatch(str(head))): return False
    tip = f"refs/remotes/origin/{trunk}"
    if _vc_git(wt, "merge-base", "--is-ancestor", base, tip).returncode != 0: return False
    fork = _vc_git(wt, "merge-base", head, tip).stdout.strip()
    return bool(TB_SHA_RE.fullmatch(fork)) and _vc_git(wt, "merge-base", "--is-ancestor", fork, base).returncode == 0
def _vc_at(s):
    try: return datetime.datetime.fromisoformat(str(s.get("at"))).timestamp()
    except ValueError: return 0.0
def vc_find(inp, wt, cfg=None):
    """The runner's check of the head in `inp` (current inputs of the worktree), whatever origin/<trunk> tip it was pinned to (review
    fix round 2): {"state", "key", "base", "status"} or None. state: "done" (published and trusted), "pending" (queued or running),
    "stale" (a running record left by a runner that died) or "ended" (finished without a usable result). A record counts only when
    it is the runner's own status file, its key is vc_key of this commit, tree, node, command and version with the record's base,
    and that base passes vc_base_ok. Order: done, pending, stale, ended; within one state the newest record.
    PR-BQ-B: when the head has none of these but a stale one, vc_find_history may give another commit's green result ("ran": its id)."""
    c = cfg or vc_cfg(); repo, root = inp["repo"], c["root"]
    cands = {inp["key"]: (vc_status(repo, inp["key"], root) or {}, inp["base"])}   # the current tip's own key, with or without a record
    sdir_ = os.path.join(root, repo, "status")
    try: names = os.listdir(sdir_) if os.path.isdir(sdir_) and vc_trusted(sdir_, root, entries=False) else []
    except OSError: names = []
    for n in names:
        k = n[:-5] if n.endswith(".json") else ""
        if not VC_KEY_RE.fullmatch(k) or k in cands: continue
        s = vc_status(repo, k, root)
        if not s or s.get("head") != inp["head"] or s.get("tree") != inp["tree"]: continue
        try:
            if vc_key(repo, inp["head"], inp["tree"], s.get("base"), inp["node"], inp["command"], inp["version"]) != k: continue
        except ValueError: continue
        cands[k] = (s, s["base"])
    ok = {}; found = {}
    for k, (s, b) in cands.items():
        if vc_ready(repo, k, root): state = "done"
        elif not s: continue
        elif vc_pending(s, c): state = "pending"
        elif s.get("state") in ("queued", "running"): state = "stale"
        else: state = "ended"
        if b not in ok: ok[b] = b == inp["base"] or vc_base_ok(wt, inp["trunk"], inp["head"], b)
        if ok[b]: found.setdefault(state, []).append({"state": state, "key": k, "base": b, "status": s})
    for state in ("done", "pending", "history", "stale", "ended"):
        if state == "history":
            f = vc_find_history(inp, wt, c, names) if not found.get("ended") else None
            if f: return f
        if found.get(state): return max(found[state], key=lambda f: (_vc_at(f["status"]), f["base"] == inp["base"]))
    return None
def vc_find_history(inp, wt, c, names):
    """PR-BQ-B: the newest published, trusted and green check of another commit with the same tree, node, command and version whose
    stored history key equals the one of this head against that check's own base. Fails closed: no key, no match, no reuse."""
    repo, root = inp["repo"], c["root"]; hits = []; mine = {}
    if not c["history_reuse"]: return None
    for n in names:
        k = n[:-5] if n.endswith(".json") else ""
        s = vc_status(repo, k, root) if VC_KEY_RE.fullmatch(k) else None
        if not s or s.get("state") != "published" or s.get("tree") != inp["tree"] or s.get("head") == inp["head"] or not VC_KEY_RE.fullmatch(str(s.get("history_key"))): continue
        try:
            if vc_key(repo, s.get("head"), inp["tree"], s.get("base"), inp["node"], inp["command"], inp["version"]) != k or not vc_ready(repo, k, root): continue
            if open(os.path.join(vc_dir(repo, k, root), "exit-code"), encoding="utf-8").read() != "0\n": continue
        except (OSError, ValueError): continue
        b = s["base"]
        if b not in mine: mine[b] = vc_own_history_key(dict(inp, base=b), wt) if vc_base_ok(wt, inp["trunk"], inp["head"], b) else None
        if mine[b] == s["history_key"]: hits.append({"state": "done", "key": k, "base": b, "status": s, "ran": s["head"]})
    return max(hits, key=lambda f: _vc_at(f["status"])) if hits else None
def vc_worktree(id):
    """In the unit's own private tmp (bark-agent, 700; bound as /tmp only into bqv-verify-<id>), like the baseline's: no agent
    sandbox can change the tree under the run."""
    return f"{agent_tmpdir('verify-' + id)}/wt"
def vc_cpus(id):
    """TCW: the CPU list of the item's check unit. verified_cache.cpus unset: agent_cpus of the unit, as before (a crc32 window, so
    two checks may share CPUs while others idle). cpus = 0 (or every CPU): no pin. cpus = n: n CPUs from the check's own slot
    (_vc slot_of, 0 .. max_running-1), so the checks that run at once get disjoint windows."""
    n = vc_cfg()["cpus"]
    if n is None: return agent_cpus(f"verify-{id}")
    total = os.cpu_count() or 1
    if n <= 0 or n >= total: return None
    start = (_vc["slot_of"].get(id, 0) * n) % total
    return ",".join(str((start + i) % total) for i in range(n))
def vc_unit_props():
    """TCW: verified_cache.cpu_weight / nice for the check unit, after every other property (systemd keeps the last), so a check
    that implementers and reviewers sit waiting on need not yield to their own runs (PR-BQ-A gives box units CPUWeight 25,
    agent_user.extra_properties may set others). Unset: nothing added (today's units)."""
    c = vc_cfg()
    return ([f"CPUWeight={c['cpu_weight']}"] if c["cpu_weight"] else []) + ([f"Nice={c['nice']}"] if c["nice"] is not None else [])
def vc_pinned(cmd, base, cfg=None):
    """tb_pinned plus verified_cache.env (TCW): `export BARK_BASE_REF=<base> BARK_COMMIT_SCOPE_BASE=<base> [K=V ...]; cmd`."""
    env = (cfg or vc_cfg())["env"]
    p = tb_pinned(cmd, base)
    if not env: return p
    head, rest = p.split("; ", 1)
    return head + "".join(f" {k}={env[k]}" for k in sorted(env)) + "; " + rest
def vc_run_step(id, wt, cmd, timeout, cancel=None, **kw):
    """One command in the verify worktree as bark-agent in the sandbox (unit bqv-verify-<id>). (rc, stdout, stderr); rc 124 on a
    timeout. A set `cancel` (a newer head of the item) stops the unit within seconds; rc is then whatever the stop left. kw: the build
    cache's binds (BcPlan.kw), nothing without it."""
    uid = f"verify-{id}"; tdir = agent_tmpdir(uid)
    full = sandbox_cmd(uid, "/tmp" + wt[len(tdir):] if wt.startswith(tdir + "/") else wt, ["bash", "-c", cmd], "bqv", **kw)
    cpus = vc_cpus(id)
    props = ([f"CPUAffinity={cpus.replace(',', ' ')}"] if cpus else []) + vc_unit_props()
    if props: full = full[:full.index("--")] + [x for pr in props for x in ("-p", pr)] + full[full.index("--"):]
    p = subprocess.Popen(full, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    box = {}
    reader = threading.Thread(target=lambda: box.update(zip(("o", "e"), p.communicate())), daemon=True); reader.start()
    end = time.time() + timeout
    while reader.is_alive():
        reader.join(min(5, max(0.05, end - time.time())))
        if reader.is_alive() and (time.time() >= end or (cancel is not None and cancel.is_set())):
            stop_unit(f"bqv-{uid}"); reader.join(60)
            if time.time() >= end: return 124, box.get("o") or "", (box.get("e") or "") + f"\n(timed out after {timeout} s)\n"
            break
    return p.returncode if p.returncode is not None else 1, box.get("o") or "", box.get("e") or ""
def vc_output(inp, rc, out, err):
    return (f"# bark-queue verified tree (queue-51): {inp['repo']} tree {inp['tree']} (commit {inp['head']})\n# command: {inp['command']}\n"
            f"# base: BARK_BASE_REF={inp['base']} BARK_COMMIT_SCOPE_BASE={inp['base']} (origin/{inp['trunk']} when the key was computed)\n"
            f"# node major: {inp['node']}\n# exit code: {rc}\n"
            f"# --- stdout ---\n{out}{'' if not out or out.endswith(chr(10)) else chr(10)}# --- stderr ---\n{err}")
def vc_compute(id, inp, cancel=None, cold=False):
    """Make a fresh detached worktree at the key's commit, run node --version, install, build, check and read the gate summary in
    it, and publish. Returns "published", "setup-failed", "timeout", "node-mismatch", "no-summary", "moved" (HEAD or tree changed),
    "changed" (a tracked or untracked, not ignored, file differs after the run), "withheld" (secret-shaped output) or "superseded"
    (a newer head of the item cancelled it). Only "published" writes a result folder.
    PR-BQ-B: with build_cache on, install and build may use the store; a run that fails with it is done again with `cold`, without it."""
    c = vc_cfg(); repo, key = inp["repo"], inp["key"]; rc_ = c["repos"][repo]
    if vc_ready(repo, key, c["root"]): return "published"
    rpath = agent_repo_path(repo); wt = vc_worktree(id); tdir = agent_tmpdir(f"verify-{id}")
    private = wt.startswith(tdir + "/")
    if private: subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, tdir], cwd="/", capture_output=True)
    def clear():
        git(rpath, "worktree", "remove", "--force", wt)
        if private: subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", wt], cwd="/", capture_output=True)
        elif os.path.lexists(wt): shutil.rmtree(wt, ignore_errors=True)
        git(rpath, "worktree", "prune")
    clear(); plan = BcPlan()
    try:
        git(rpath, "worktree", "add", "-q", "--detach", wt, inp["head"], check=True)
        if git(wt, "rev-parse", "HEAD").stdout.strip() != inp["head"] or git(wt, "rev-parse", "HEAD^{tree}").stdout.strip() != inp["tree"]:
            return "moved"
        started = time.time(); end = started + c["timeout_s"]
        vc_set_status(repo, key, "running", c["root"], item=id, head=inp["head"], tree=inp["tree"], base=inp["base"], node=inp["node"])
        log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: running `{inp['command']}` once for tree {inp['tree'][:8]} "
            f"(base {inp['base'][:8]}, node {inp['node']}, key {key[:12]})")
        codes = {}; outputs = {}; history = vc_own_history_key(inp, wt); step_s = {}
        if not cold and bc_cfg()["enabled"]: plan = bc_plan(repo, wt, inp["node"], rc_["install"], rc_["build"])
        steps = [("node", "node --version"), ("install", plan.install(rc_["install"])), ("build", plan.build(rc_["build"])), ("check", rc_["check"])]
        if rc_["summary"]: steps.append(("summary", "cat -- " + shlex.quote(rc_["summary"])))
        for name, cmd in steps:
            if cancel is not None and cancel.is_set(): return "superseded"
            t0 = time.time()
            rc, o, e = vc_run_step(id, wt, vc_pinned(cmd, inp["base"], c), max(1, int(end - time.time())), cancel, **plan.kw())
            step_s[name] = int(time.time() - t0)
            if cancel is not None and cancel.is_set(): return "superseded"
            if rc == 124: log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: {name} timed out; nothing published"); return "timeout"
            codes[name] = rc
            if (name in ("install", "build") and rc != 0 and plan.warm) or bc_blames_mount(plan, rc, o, e):
                raise BcColdRerun(f"{name} failed rc={rc}: {scrub(' '.join((e or o).split())[-200:])}")
            if name == "node":
                m = re.search(r"\bv(\d{1,3})\.\d+\.\d+", o)
                if rc != 0 or not m or int(m.group(1)) != inp["node"]:
                    log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: the sandbox node is not major {inp['node']} ({scrub(o.strip()[:40])}); nothing published")
                    return "node-mismatch"
            elif name in ("install", "build") and rc != 0:
                log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: {name} failed rc={rc}: {scrub(' '.join((e or o).split())[-300:])}; nothing published, agents run the check themselves")
                return "setup-failed"
            elif name == "check": outputs["check.txt"] = vc_output(inp, rc, o, e); outputs["exit-code"] = f"{rc}\n"
            elif name == "summary":
                try: json.loads(o)
                except ValueError: o = ""
                if rc != 0 or not o.strip():
                    log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: no readable {rc_['summary']} after the check; nothing published"); return "no-summary"
                outputs["gate-summary.json"] = o if o.endswith("\n") else o + "\n"
        if git(wt, "rev-parse", "HEAD").stdout.strip() != inp["head"] or git(wt, "rev-parse", "HEAD^{tree}").stdout.strip() != inp["tree"]:
            log(f"{id}: runner check (queue-51): the worktree left {inp['head'][:8]} during the run; result discarded"); return "moved"
        st = git(wt, "status", "--porcelain", "--untracked-files=normal")
        changed = [x[3:] for x in st.stdout.splitlines() if x.strip()]
        if st.returncode != 0 or changed:
            why = f"git status rc={st.returncode}" if st.returncode != 0 else f"{len(changed)} changed or untracked file(s), first {changed[0][:80]}"
            if plan.warm: raise BcColdRerun(f"the tree changed during the run ({scrub(why)})")
            log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: the tree changed during the run ({scrub(why)}); nothing published"); return "changed"
        kinds = sorted({k for t in outputs.values() for k in ss_redact(t)[1]})
        if kinds:
            log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: secret-shaped output ({', '.join(kinds)}; the value is not logged); not published"); return "withheld"
        meta = {k: inp[k] for k in ("repo", "trunk", "head", "tree", "base", "node", "command", "version", "key")}
        meta.update(item=id, exit_codes=codes, seconds=int(time.time() - started), steps={n: cmd for n, cmd in steps}, step_seconds=step_s,
                    queued_seconds=max(0, int(started - _vc["queued_at"].get(key, started))), cpus=vc_cpus(id) or "",
                    env=dict(c["env"], BARK_BASE_REF=inp["base"], BARK_COMMIT_SCOPE_BASE=inp["base"]),
                    finished=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
        if history: meta["history_key"] = history
        if plan.enabled: meta["build_cache"] = plan.record()
        d = vc_publish(repo, key, outputs, meta, c["root"])
        log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: published {d} (check rc={codes['check']}, {meta['seconds']} s)")
        return "published"
    except BcColdRerun as e: log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: {e} with the build cache; again without it (PR-BQ-B)")
    finally: plan.close(); clear()
    return vc_compute(id, inp, cancel, cold=True)
_vc = {"lock": threading.Lock(), "cond": threading.Condition(), "threads": {}, "by_item": {}, "tries": {}, "running": 0,
       "line": [], "seq": 0, "slots": set(), "slot_of": {}, "queued_at": {}, "run_at": {}}
def _vc_admit(id, key, cancel, c):
    """TCW: wait for a check slot. order fifo (default): the checks run in the order they were queued, so no check waits behind
    later ones (the old loop let whichever thread woke first take a freed slot; 17-25 Dec the longest queue wait was 7.9 h,
    and a replay of those arrivals first-in-first-out caps it at 2.6 h; the mean stays the same). order any: the old loop. True when admitted (the caller then holds a slot and its number in _vc slot_of[id]); False when cancelled first."""
    with _vc["cond"]:
        _vc["seq"] += 1; me = _vc["seq"]; _vc["line"].append(me)
        try:
            while not cancel.is_set() and (_vc["running"] >= vc_cfg()["max_running"] or (c["order"] == "fifo" and _vc["line"][0] != me)):
                _vc["cond"].wait(15)
        finally:
            _vc["line"].remove(me); _vc["cond"].notify_all()   # the next in line may go (or move to the head of the line)
        if cancel.is_set(): return False
        _vc["running"] += 1
        slot = next(i for i in range(len(_vc["slots"]) + 1) if i not in _vc["slots"])
        _vc["slots"].add(slot); _vc["slot_of"][id] = slot; _vc["run_at"][key] = time.time()
        return True
def _vc_release(id, key):
    with _vc["cond"]:
        _vc["running"] -= 1; _vc["slots"].discard(_vc["slot_of"].pop(id, -1)); _vc["run_at"].pop(key, None); _vc["queued_at"].pop(key, None)
        _vc["cond"].notify_all()
def _vc_work(id, inp, cancel, prev):
    if prev is not None: prev.join()   # the item's superseded run stops first: one bqv-verify-<id> unit at a time
    c = vc_cfg(); repo, key = inp["repo"], inp["key"]; res = "superseded"
    if _vc_admit(id, key, cancel, c):
        try: res = vc_compute(id, inp, cancel)
        except Exception as e:
            res = "error"; log(f"{id}: runner check (queue-51) at {inp['head'][:8]} failed: {type(e).__name__}: {scrub(str(e)[:200])}")
        finally: _vc_release(id, key)
    else: _vc["queued_at"].pop(key, None)
    if res == "withheld":
        with _vc["lock"]: _vc["tries"][inp["head"]] = c["max_attempts"]   # never retried, like the baseline
    info = {k: inp[k] for k in ("head", "tree", "base", "node")}   # vc_find matches a head's records by these (review fix round 2)
    if res != "published" or not vc_ready(repo, key, c["root"]):
        vc_set_status(repo, key, "superseded" if res == "superseded" else "not-published", c["root"], why=res, item=id, **info)
        if res == "superseded": log(f"{id}: runner check (queue-51) at {inp['head'][:8]}: stopped, a newer head of the item replaces it")
    else:
        try: history = json.load(open(os.path.join(vc_dir(repo, key, c["root"]), "inputs.json"), encoding="utf-8")).get("history_key")
        except (OSError, ValueError, AttributeError): history = None
        vc_set_status(repo, key, "published", c["root"], item=id, path=vc_dir(repo, key, c["root"]), **info, **({"history_key": history} if history else {}))
    try: vc_prune(repo, c["root"])
    except Exception as e: log(f"verified cache {repo}: prune failed: {str(e)[:120]}")
def vc_start(id, inp, wt=None):
    """Start the item's runner check for `inp` unless the head already has one. "done": its result exists (with wt: also a result
    for this commit pinned to an earlier origin/<trunk> tip that vc_find still accepts); "running": a check of this head is running
    (also one at an earlier tip: a moved tip never cancels or repeats a head's check, review fix round 2). A run of the item for
    another head is cancelled. Returns "done", "running", "started", "gave-up" (max_attempts runs of this head in this runner
    process) or "off". Only the runner process starts checks (not `bqueue verified`)."""
    c = vc_cfg()
    if DRY or not c["enabled"] or not inp or not _IS_RUNNER[0]: return "off"
    key, head = inp["key"], inp["head"]
    f = vc_find(inp, wt, c) if wt else None   # git calls: outside the lock
    with _vc["lock"]:
        if vc_ready(inp["repo"], key, c["root"]) or (f and f["state"] == "done"): return "done"
        th = _vc["threads"].get(key)
        if th and th.is_alive(): return "running"
        old = _vc["by_item"].get(id); prev = None
        if old and old[1].is_alive() and old[3] == head: return "running"   # the same head at another base: it finishes first
        if _vc["tries"].get(head, 0) >= c["max_attempts"]: return "gave-up"
        _vc["tries"][head] = _vc["tries"].get(head, 0) + 1
        if old and old[1].is_alive():
            old[2].set(); prev = old[1]
            with _vc["cond"]: _vc["cond"].notify_all()   # TCW: a cancelled check leaves the line now, not at its next 15 s wake-up
        cancel = threading.Event(); _vc["queued_at"][key] = time.time()
        th = threading.Thread(target=_vc_work, args=(id, inp, cancel, prev), daemon=True, name=f"verify-{id}")
        _vc["threads"][key] = th; _vc["by_item"][id] = (key, th, cancel, head)
        vc_set_status(inp["repo"], key, "queued", c["root"], item=id, head=inp["head"], tree=inp["tree"], base=inp["base"], node=inp["node"])
        th.start()
    return "started"
def vc_cancel(id):
    """Stop the item's queued or running check (its unit stops within seconds; nothing is published). True when one was running."""
    with _vc["lock"]: old = _vc["by_item"].get(id)
    if old and old[1].is_alive():
        old[2].set()
        with _vc["cond"]: _vc["cond"].notify_all()
        return True
    return False
def vc_wait(id, head, timeout, from_start=False):
    """Wait for the item's check of `head` (whatever base it was pinned to). True when none is left running.
    TCW from_start: the `timeout` clock starts when the check gets its slot, not while it waits in line, with a hard cap of four
    timeouts. Before, a review waited timeout_s + 900 s from the moment it asked: a check that had queued for most of that was
    given up ("no published result (queued)": 23 reviews, 15 more "running"), and those reviewers ran the full check themselves."""
    cur = _vc["by_item"].get(id)
    th = cur[1] if cur and cur[3] == head else None
    if not th: return True
    if not from_start: th.join(timeout); return not th.is_alive()
    t0 = time.time(); hard = t0 + 4 * timeout
    while th.is_alive() and time.time() < hard:
        ran = _vc["run_at"].get(cur[0])
        if (ran or t0) + timeout <= time.time() and (ran or not _vc["queued_at"].get(cur[0])): break
        th.join(min(5, max(0.05, hard - time.time())))
    return not th.is_alive()
def vc_applies(it, wt):
    """The runner check is for agent worktrees (the sandbox runs it as bark-agent) of a configured repo, while the cache is on."""
    c = vc_cfg()
    return bool(not DRY and c["enabled"] and in_agent_root(wt) and it.get("repo") in c["repos"])
def vc_kick(it, wt, trunk, why):
    """After an implement or fix round committed: start the check for the worktree's HEAD (no-op when done or running)."""
    if not vc_applies(it, wt): return None
    inp, no = vc_inputs(it["repo"], wt, trunk)
    if not inp:
        log(f"{it['id']}: runner check (queue-51) after {why}: not started ({no}); agents run the full check themselves"); return None
    res = vc_start(it["id"], inp, wt)
    if res != "running": log(f"{it['id']}: runner check (queue-51) after {why} at {inp['head'][:8]}: {res} (key {inp['key'][:12]})")
    return inp
class vc_watch:
    """While an implement or fix agent runs: once the worktree is clean at a new commit and HEAD has not moved for settle_s, start
    the check for it, so the agent's own final check can read the result instead of running another one (task 3). At most one
    start per head per agent run: a moved origin/<trunk> never starts another check of a head (review fix round 2)."""
    def __init__(self, it, wt, trunk): self.it, self.wt, self.trunk, self.stop, self.th = it, wt, trunk, threading.Event(), None
    def __enter__(self):
        if vc_applies(self.it, self.wt) and _IS_RUNNER[0]:
            self.th = threading.Thread(target=self._loop, daemon=True, name=f"verify-watch-{self.it['id']}"); self.th.start()
        return self
    def __exit__(self, *exc):
        self.stop.set()
        if self.th: self.th.join(30)
        return False
    def _loop(self):
        start = _vc_git(self.wt, "rev-parse", "HEAD").stdout.strip(); seen = since = None
        # review fix round 1: a run that starts on the agent's own commit (a resumed implement or fix after a runner restart, whose
        # check the restart stopped) checks that head too once it settles; the trunk tip (a fresh implement) and the head the
        # reviewers just read (a fresh fix round) are skipped, since the agent is about to commit on top of them
        ahead = _vc_git(self.wt, "rev-list", "--count", f"refs/remotes/origin/{self.trunk}..{start}").stdout.strip() if start else ""
        skip = None if ahead.isdigit() and int(ahead) > 0 and start != (sget(self.it["id"], "reviewed-sha") or "") else start
        handled = set()   # heads this run has started (or found done or running): never again, whatever origin/<trunk> does
        while not self.stop.wait(vc_cfg()["poll_s"]):
            try:
                inp, _ = vc_inputs(self.it["repo"], self.wt, self.trunk)
                if not inp or inp["head"] == skip: seen = None; continue
                if inp["head"] != seen: seen, since = inp["head"], time.time(); continue   # settle on the head, not the key
                if inp["head"] in handled or time.time() - since < vc_cfg()["settle_s"]: continue
                handled.add(inp["head"]); res = vc_start(self.it["id"], inp, self.wt)
                log(f"{self.it['id']}: runner check (queue-51) during the agent run at {inp['head'][:8]}: {res} (key {inp['key'][:12]})")
            except Exception as e: log(f"{self.it['id']}: runner check watch: {type(e).__name__}: {str(e)[:150]}")
def vc_note(inp, d):
    """inp: the head's inputs; base is the origin/<trunk> tip its published check was pinned to (it can be behind the tip); ran: the
    other commit the check ran on (vc_find_history), when it was not this one."""
    tb = os.path.join(tb_cfg()["root"], inp["repo"], inp["base"])
    where = "exactly this commit" if not inp.get("ran") else (f"commit `{inp['ran']}`, which this commit repeats (the same tree, and over base..HEAD the same messages, "
        "identities, parents, changed paths and blobs: vc_history_key; only commit ids and dates differ, so its files name that commit)")
    return (f"Runner note (queue-51): the runner has already run this repo's full check once on {where}, in its own sandbox: "
            f"`{d}` (`done` exists). Inputs: commit `{inp['head']}` (tree `{inp['tree']}`), base BARK_BASE_REF=BARK_COMMIT_SCOPE_BASE="
            f"`{inp['base']}` (the tip of origin/{inp['trunk']} when that check started; it may be behind origin/{inp['trunk']} now, as "
            f"CI pins a PR's base when its run starts), node {inp['node']}, command `{inp['command']}` in a fresh detached worktree. "
            "For this branch's full check, read `check.txt`, `exit-code` and `gate-summary.json` in that folder instead of running it "
            "again, and name the folder and its base in your review; this replaces only the branch-side full check. That result is this "
            f"branch against base `{inp['base']}`: when you re-run a gate to compare with it, pin the same base (`BARK_BASE_REF="
            f"{inp['base']} BARK_COMMIT_SCOPE_BASE={inp['base']}`); for point 4's trunk side use `<sha>` = `{inp['base']}` when "
            f"`{tb}/done` exists, else point 4 applies as written. The note holds only while `git status --porcelain` in the worktree "
            f"prints nothing and `git rev-parse HEAD` prints `{inp['head']}`: otherwise, or when the folder cannot be read, run the full "
            "check yourself. Targeted tests are still yours to run." + vc_point4_note(inp, d))
def vc_point4_note(inp, d):
    """TCW (25 Dec 2026 agent-wait audit): what a published check already answers of review point 4. 94% of reviewed checks were
    green (448 of 482 since 19 Dec), yet about 40% of reviewers still cloned origin/<trunk>, ran npm ci, build, check-protected and
    check-all --from audit-status there and polled for it (about 25 reviewer-hours a day, and CPU the waited-on checks lacked).
    Point 4 asks for the trunk only to tell a regression from a gate that is red on the trunk too; with every gate green there is
    nothing to compare. Off: verified_cache.green_answers_point4 = false. "" when the exit code cannot be read."""
    if not vc_cfg()["green_answers_point4"]: return ""
    try: rc = open(os.path.join(d, "exit-code"), encoding="utf-8").read().strip()
    except OSError: return ""
    if rc == "0":
        return (" Point 4 (TCW): that check is green (exit code 0: every gate passed, protected-regions and the history "
                "secret scan included; item areas stay yours under point 2), so point 4 is answered by that folder: do not clone the trunk, do not run `check-protected.mjs` or "
                "`check-all.mjs --from audit-status` at origin/" + inp["trunk"] + ", and do not run the full check again on this branch. "
                "No gate can be a regression when none fails. Name the folder and its exit code in your review and spend the time on the diff.")
    return (f" Point 4 (TCW): that check is red (exit code {rc}). Compare only the gates whose status is not `pass` in its "
            f"`gate-summary.json` with the trunk, at base `{inp['base']}` (the base the check used, not a newer tip): run just those "
            "gates there; every other gate passed on this branch and needs no trunk run.")
def vc_review_note(it, wt, trunk, rsha):
    """The runner line for the review prompt of the round at head rsha: the result folder when the runner's check of exactly this
    clean commit is published (it waits for a check of the head that is queued or running), else "" (the reviewers run the check
    themselves). Review fix round 2: the result is the head's whatever origin/<trunk> tip it was pinned to (vc_find); a tip that
    moves before or during the wait neither restarts nor discards it, and the note names that base."""
    if not vc_applies(it, wt): return ""
    id = it["id"]; c = vc_cfg()
    inp, why = vc_inputs(it["repo"], wt, trunk)
    if not inp or inp["head"] != rsha:
        log(f"{id}: runner check (queue-51) for the review of {str(rsha)[:14]}: none ({why or 'HEAD moved'}); reviewers run the full check themselves")
        return ""
    if vc_start(id, inp, wt) in ("started", "running"):
        sset(id, "phase", f"runner check (queue-51) of {rsha[:8]}: waiting for the one full check the reviewers will read")
        try: vc_wait(id, rsha, c["timeout_s"] + 900, from_start=c["review_wait_from_start"])
        finally: sdel(id, "phase")
    again, why = vc_inputs(it["repo"], wt, trunk)
    f = vc_find(again, wt, c) if again and again["head"] == rsha else None
    if not f or f["state"] != "done":
        s = (f or {}).get("status") or {}
        log(f"{id}: runner check (queue-51) at {rsha[:8]}: no published result ({why or s.get('why') or s.get('state') or 'none'}); reviewers run the full check themselves")
        return ""
    d = vc_dir(it["repo"], f["key"], c["root"])
    log(f"{id}: runner check (queue-51) at {rsha[:8]}: reviewers read {d}, pinned to base {f['base'][:8]}")
    return vc_note(dict(again, base=f["base"], key=f["key"], ran=f.get("ran")), d)
def vc_red_gates(d):
    """TCW: the gate names whose status is not `pass` in a published folder's gate-summary.json ([] when unreadable)."""
    try: g = json.load(open(os.path.join(d, "gate-summary.json"), encoding="utf-8")).get("gates") or []
    except (OSError, ValueError, AttributeError): return []
    return [str(x.get("name"))[:80] for x in g if isinstance(x, dict) and x.get("status") != "pass"]
def vc_handoff_fix(it, wt, base, branch, runner, fix_t, item_prompt, resume_note, rnd):
    """TCW hand-off (verified_cache.handoff): before review round `rnd`, wait for the runner's check of HEAD without any agent
    session; when it is published red, run up to handoff_fixes fresh fix sessions (tag checkfix<rnd>[-n]) that get the folder and
    the failing gates, then push. Like the pre-review-gate fix, these are not review fix rounds: they stand in for the red-check
    fixes the implementer used to make while it sat in `bqueue verified --wait`. A restart never repeats a session that started
    (state/<id>/handoff-<tag>) and pushes what such a session committed. Returns None (go on to the review) or (status, note)."""
    id = it["id"]; c = vc_cfg()
    if not vc_applies(it, wt): return None
    for n in range(c["handoff_fixes"]):
        tag = f"checkfix{rnd}" + ("" if n == 0 else f"-{n + 1}")
        head = git(wt, "rev-parse", "HEAD").stdout.strip()
        if sget(id, f"handoff-{tag}"):   # started before a restart: push what it committed, never run it again
            if head != (sget(id, "pushed-sha") or "") and not push(it, wt, branch):
                return ("done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or "push failed after the check fix")
            continue
        inp, why = vc_inputs(it["repo"], wt, base)
        if not inp: log(f"{id}: hand-off check before review round {rnd}: none ({why}); the reviewers read or run the check"); return None
        if vc_start(id, inp, wt) in ("started", "running"):
            sset(id, "phase", f"runner check (queue-51) of {inp['head'][:8]}: waiting, no agent session (hand-off)")
            try: vc_wait(id, inp["head"], c["timeout_s"] + 900, from_start=c["review_wait_from_start"])
            finally: sdel(id, "phase")
        f = vc_find(inp, wt, c)
        if not f or f["state"] != "done": return None   # no usable result: the review note falls back as before
        d = vc_dir(it["repo"], f["key"], c["root"])
        try: rc = open(os.path.join(d, "exit-code"), encoding="utf-8").read().strip()
        except OSError: return None
        if rc == "0": return None
        red = vc_red_gates(d)
        sset(id, f"handoff-{tag}", inp["head"])
        setstatus(id, "check-fix", f"the runner's full check of {inp['head'][:8]} is red ({', '.join(red)[:160] or 'exit ' + rc}); fixing before review")
        log(f"{id}: hand-off: the runner's check of {inp['head'][:8]} is red (exit {rc}; {', '.join(red)[:200] or 'no gate summary'}); {tag} before review round {rnd}")
        prompt = (fix_t + f"\n\n# RUNNER FULL CHECK FAILURE ({tag})\n\nThe runner's full check of your commit `{inp['head']}` is red (exit code {rc}). "
                  f"Read `{d}/check.txt` and `{d}/gate-summary.json` (read-only; base BARK_BASE_REF=BARK_COMMIT_SCOPE_BASE={f['base']}). "
                  f"Failing gates: {', '.join(red) or 'see check.txt'}. Fix them with new commits, rerun those gates (pinned to that base) "
                  "and their targeted tests, then end; do not run or wait for the full check (the runner checks your new commit).\n\n"
                  "---\n\n# ITEM PROMPT\n\n" + item_prompt)
        before = commits_ahead(wt, base)
        with vc_watch(it, wt, base):
            ok, _txt = run_agent(id, "fix", runner, wt, prompt, tag, resume_note)
        if is_dirty(wt):
            log(f"{id}: {tag} left uncommitted changes; dropped (git reset --hard HEAD && git clean -fd), as after a pre-review fix")
            git(wt, "reset", "--hard", "HEAD"); git(wt, "clean", "-fd")
        if commits_ahead(wt, base) == before:
            log(f"{id}: {tag} made no commit (ok={ok}); the review reads the red check"); return None
        vc_kick(it, wt, base, tag)
        if not push(it, wt, branch):
            return ("done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or f"push failed after {tag}")
        vc_kick(it, wt, base, f"push after {tag}")
    return None
def vc_agent_note(it, wt):
    """The runner line for the implement and fix prompts: how to read the runner's check for the final full check (task 3)."""
    if not vc_applies(it, wt): return ""
    c = vc_cfg()
    q = f"python3 {HOME}/bqueue.py verified {it['id']} --wt {wt}"
    if c["handoff"]:   # TCW: the agent ends after its commit; the runner waits for the check without a live session
        fix = (f"If it is red, the runner starts a fix session with its failing gates (at most {c['handoff_fixes']} per round) before the "
               "review" if c["handoff_fixes"] else "If it is red, the reviewers see it and the review round fixes it")
        return (f"Runner note (queue-51, hand-off): the runner runs this repo's full check (`{vc_command(c['repos'][it['repo']])}`) once "
                "per commit in its own sandbox, after you end. Do not run the full check yourself, do not wait or poll for the runner's "
                f"check (`{q}` is for a resumed session only) and do not start background checks to wait for: commit your final work, "
                "leave the worktree clean and give your final answer. The definition of done's full-check point is then met by the "
                f"runner's check of your final commit, which the reviewers read. {fix}. Say `full check: left to the runner` in your "
                "answer. Targeted tests (`node scripts/affected.mjs` and the tests it names, scoped package tests, typecheck) stay "
                "yours to run before you commit.")
    return (f"Runner note (queue-51): the runner runs this repo's full check (`{vc_command(c['repos'][it['repo']])}`) once per commit "
            f"in its own sandbox, starting when your worktree is clean and HEAD has not moved for {c['settle_s']} s. For your final full "
            f"check, commit everything first, then run `{q} --wait 540` (Bash timeout 600000; run it again while it prints `running`). "
            "`done <folder>`: that folder's `check.txt`, `exit-code` and `gate-summary.json` are the full check of your HEAD; read them "
            "instead of running the check again, fix what is red and commit (a new commit gets a new check). The line names the "
            "origin/<trunk> tip that check was pinned to; to compare a gate you re-run with it, set `BARK_BASE_REF` and "
            "`BARK_COMMIT_SCOPE_BASE` to that SHA. `none: ...`: leave the full check to the runner; do not run it yourself. Run the affected tests and `npm run typecheck`.")

FULL_CHECK_OVERRIDE = ("\n\n---\n\nRunner override (implement and fix only): leave the full check (`npm run check`, `{check}`) to the runner; "
    "do not run it yourself. This overrides any instruction in the item prompt above, including its numbered steps, DONE criteria and "
    "verification section, that asks you to run the full check, to make it green, or to report its result. Run the affected tests "
    "(`node scripts/affected.mjs` and the tests it names), scoped package tests and `npm run typecheck` instead. In your final answer, "
    "report the runner's full-check result from `bqueue verified` when it is available, otherwise say it is pending or unavailable.")
def with_full_check_override(prompt, it):
    """Implement and fix prompts end with this override, after the item text, so an item-level full-check instruction never wins.
    The item text itself is not edited, and review prompts do not get the override (reviewer behavior stays as on main)."""
    if kind_of(it) == "research": return prompt
    return prompt + FULL_CHECK_OVERRIDE
def adopt_own_pr(it, prs):
    """If an open PR's head is this item's own queue branch (queue/<id>-...), e.g. a manual session did the item,
    adopt it: the runner reviews and labels that PR instead of waiting on it forever."""
    id = it["id"]
    if sget(id, "pr") or not prs: return
    for pr in prs:
        if re.fullmatch(rf"queue/{re.escape(id)}-\d{{4}}-\d{{2}}-\d{{2}}", pr.get("head") or ""):
            sset(id, "pr", pr["url"]); sset(id, "branch", pr["head"])
            log(f"{id}: adopted existing PR {pr['url']} on its own branch {pr['head']}; it will be reviewed, not re-implemented")
            return
