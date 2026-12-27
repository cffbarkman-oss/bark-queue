"""bqlib/github.py: gh and git wrappers, the bark-agent process wrappers, PR, label and CI reads, reruns, CI policy state and MAIN-RED.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import zlib, os, json, re, time, subprocess, datetime, signal, glob, shlex, stat, hashlib, hmac, base64, tempfile
from bqlib.common import DRY, ETHERSCAN_ENV, HOME, P, QUEUE_TSV, _IS_RUNNER, now_s
from bqlib.settings import CLAUDE_TOKEN_VARS, REPOS, SECRET_NOTE, SETTINGS, log, pool_dir_fault, relhome, scrub
from bqlib.state import path_inside, report_dir, sdel, sdir, secret_hit_files, secret_sweep, sget, sset, status
from bqlib.tsv import parse_tsv, save_open_pr_list

def post_agent_text(id, url, path, sources=()):
    """The one way agent-written text (a review, the implementer's summary) reaches GitHub. The file is scanned first; it is
    not posted when it, or a transcript it was made from (`sources`), had a secret-shaped hit (queue-08). True when posted."""
    if SETTINGS.get("secret_scan", True):
        secret_sweep(id, [path])
        hit = secret_hit_files(id); bad = [relhome(p) for p in [path] + list(sources) if relhome(p) in hit]
        if bad:
            with open(os.path.join(sdir(id), "secret-unposted"), "a", encoding="utf-8") as f: f.write(f"{now_s()}\t{relhome(path)}\n")
            log(f"{id}: {relhome(path)} is not posted to GitHub: {SECRET_NOTE} ({', '.join(bad)})")
            return False
    if DRY and url:   # dry runs post nothing; tests read what would have been posted
        with open(os.path.join(sdir(id), "dry-posted"), "a", encoding="utf-8") as f: f.write(relhome(path) + "\n")
    pr_comment(url, path); return True

# ---------- GitHub (cached) ----------
_prcache = {}
# ---------- bark-agent sandbox (owner pick B1, 9 Dec 2026) ----------
# Items in agent mode live under AGENT_ROOT, owned by the no-sudo user bark-agent. Every git command on them runs as
# bark-agent (its own fine-grained token), and every agent, setup or later-gate run is a transient systemd service as
# bark-agent: /home and /srv hidden except a read-only list of paths, the reports folder writable, no sudo
# (NoNewPrivileges), other processes invisible, private /tmp on disk. Rollback: settings agent_user.enabled = false.
# What each kind of unit may see and load (queue-20) is set out after SANDBOX_RO_DEFAULT below.
AGENT_ROOT = "/srv/bark-work"
AGENT_USER = "bark-agent"
AGENT_GIT = "/usr/local/bin/bark-agent-git"
def in_agent_root(path): return bool(path) and str(path).startswith(AGENT_ROOT + "/")
def agent_repo_path(repo_name): return f"{AGENT_ROOT}/repos/{repo_name}"
def agent_git_cmd(args, env=None):
    return ["sudo", "-n", "-u", AGENT_USER, "-H"] + (["env"] + [f"{k}={v}" for k, v in (env or {}).items()] if env else []) + [AGENT_GIT] + list(args)
def agent_tmpdir(id): return f"{AGENT_ROOT}/tmp/{id}"
SANDBOX_RO_DEFAULT = ["/home/bark/bark-context", "/home/bark/code/bark-queue", "/home/bark/code/BLOOM", "/home/bark/code/bark-recon",
                      "-/home/bark/code/claude-review", "/home/bark/.npm-global", "/home/bark/.local/bin/claude", "-/srv/bark-queue"]
PROGRAMS_RO_DEFAULT = ["/home/bark/.cargo", "/home/bark/.rustup", "/home/bark/.avm", "/home/bark/.local/share/solana", "/home/bark/.cache/solana"]
# ---------- least privilege per unit (queue-20; rev-bq-04 bq4-005 (b) and (c)) ----------
# sandbox_cmd's prefix names the kind of unit:
#   bqa-<id>   an agent session, or the pool usage read: the only kind that loads token files: Claude, GitHub, and Etherscan for listed items.
#   bqs-<id>   the setup (npm ci) in the item's worktree: it runs the install scripts of every package in the lockfile.
#   bqv-later-<id>, bqv-verify-<id>, bqv-baseline-<repo>: the later gates, the runner's check, the trunk baseline (PR or trunk code).
#   bqv-seed-<repo>: the trunk build whose dist/ becomes a build-cache seed (PR-BQ-B, bqlib/build_cache.py).
# bqs and bqv are "box units". They need no token: npm reads the public registry and the gates are offline. So a box unit loads no
# EnvironmentFile and no Claude login, and unsets the token names. It binds neither the reports folder nor the agent home, which
# holds the token files, every pool's Claude login, ~/.gitconfig (git on the host reads it) and the npm cache agent units run npx
# from. HOME is the unit's own /tmp, so npm caches there.
# Under AGENT_ROOT a box unit sees just one repo clone, its item's, read-only. A bqs unit also gets its item's own worktree,
# read-write. A bqv unit's checkout is in its own /tmp already. Which repo it is comes from the unit name and the queue row, never
# from a file in a worktree. A bind with a link in it, or one that is not a folder of its own under wt/ or repos/, refuses the unit
# (SandboxRefused), so nothing starts.
# Rollback: agent_user.box_least_privilege = false brings back the box units from before, word for word.
# A bqa unit keeps its binds unless agent_user.own_worktree_only is on. It is off by default, like readonly_token; T3 turns it
# on after a canary. Then a bqa unit binds its own worktree and its repo's clone read-write, that clone's .git/hooks and
# .git/config read-only (git on the host, bark-agent-git, reads both), and no other worktree or clone.
UNIT_PREFIXES = ("bqa", "bqs", "bqv")
BOX_PREFIXES = ("bqs", "bqv")
# PR-BQ-A: background setup/verify units yield CPU and IO to interactive agent units. Isolation (B1) is unchanged.
BOX_CPU_PROPS = ("CPUWeight=25", "Nice=10", "IOSchedulingClass=best-effort", "IOSchedulingPriority=6")
AGENT_CPU_PROPS = ("CPUWeight=100",)
def no_box_priority(props):
    """cw-check-cpu-placement: agent_user.extra_properties without the keys BOX_CPU_PROPS sets. systemd takes the last value of a
    repeated property and the extras come last, so an extra CPUWeight or Nice meant for agents undid the lower priority of box units."""
    keys = {b.split("=", 1)[0] for b in BOX_CPU_PROPS}
    return [p for p in props if str(p).split("=", 1)[0].strip() not in keys]
# Per-unit V8 bytecode cache. /tmp is the unit's own bind (or TemporaryFileSystem for a codex unit), never a shared
# writable folder across bark and bark-agent.
NODE_COMPILE_CACHE = "/tmp/v8-compile-cache"
BOX_ITEM_KINDS = ("later-", "verify-")   # bqv-later-<item>, bqv-verify-<item>
BOX_REPO_KINDS = ("baseline-", "seed-")   # bqv-baseline-<repo>, bqv-seed-<repo>
BOX_DROP_KEYS = frozenset(("EnvironmentFile", "LoadCredential", "LoadCredentialEncrypted", "SetCredential", "SetCredentialEncrypted",
                           "ImportCredential", "PassEnvironment"))   # extra_properties a box unit never takes: they load secrets
BOX_UNSET = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "ETHERSCAN_API_KEY", "CLAUDE_CONFIG_DIR") + tuple(CLAUDE_TOKEN_VARS)
BIND_PATH_RE = re.compile(r"/[A-Za-z0-9._@+/-]+")   # nothing systemd reads as a separator (space, colon) or a prefix
UNIT_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
class SandboxRefused(RuntimeError):
    """queue-20: the binds of a unit cannot be worked out safely, so none starts. The text names the unit and paths only."""
def box_least_privilege():
    """queue-20: agent_user.box_least_privilege, on unless it is false (or 0, "false", "off", "no"): an odd value keeps it on."""
    return (SETTINGS.get("agent_user") or {}).get("box_least_privilege", True) not in (False, 0, "false", "off", "no")
def own_worktree_only():
    """queue-20: agent_user.own_worktree_only for bqa units. Any true value counts as on, like readonly_token."""
    return bool((SETTINGS.get("agent_user") or {}).get("own_worktree_only"))
def unit_repo(id, prefix):
    """queue-20: the repo whose agent clone a unit may see, from the unit name as the runner makes it (never from a file in a
    worktree, which bark-agent writes). bqa-<item> and bqs-<item>: the item's queue row. bqv-later-<item> and
    bqv-verify-<item>: that item's row. bqv-baseline-<repo> and bqv-seed-<repo>: that repo. None unless it is a repo of repos.json."""
    sid, repo = str(id or ""), ""
    if prefix == "bqv":
        kind = next((k for k in BOX_ITEM_KINDS if sid.startswith(k)), None)
        if kind: repo = str((item_row(sid[len(kind):]) or {}).get("repo") or "")
        else: repo = next((sid[len(k):] for k in BOX_REPO_KINDS if sid.startswith(k)), "")
    else: repo = str((item_row(sid) or {}).get("repo") or "")
    return repo if UNIT_REPO_RE.fullmatch(repo) and repo in REPOS else None
def own_bind(path, under, what, kind="dir"):
    """queue-20: `path` as a bind source, else SandboxRefused. It must be an absolute path strictly inside `under` (itself inside
    AGENT_ROOT), with no character systemd reads as a separator, and no link from AGENT_ROOT down: bark-agent owns wt/ and
    repos/, and a link there could point at the agent home or at every worktree. A link above AGENT_ROOT (a /srv on another disk)
    is the host's own and is allowed. It must be a folder (or a regular file, for kind "file")."""
    p = os.path.normpath(str(path or "")) if path else ""
    if not BIND_PATH_RE.fullmatch(p): raise SandboxRefused(f"{what} {str(path)[:120]!r} is not a plain absolute path")
    if not path_inside(p, under) or p == os.path.normpath(under) or not path_inside(under, AGENT_ROOT):
        raise SandboxRefused(f"{what} {p} is not a folder of its own under {under}")
    real, want = os.path.realpath(p), os.path.join(os.path.realpath(AGENT_ROOT), os.path.relpath(p, AGENT_ROOT))
    if real != want: raise SandboxRefused(f"{what} {p} has a link in it (it resolves to {real})")
    if not (os.path.isfile(p) if kind == "file" else os.path.isdir(p)): raise SandboxRefused(f"{what} {p} is not a {'file' if kind == 'file' else 'folder'}")
    return p
def unit_binds(id, wt, prefix, box, own):
    """queue-20: (read-write, read-only) bind sources under AGENT_ROOT for one unit, besides its own /tmp. With neither box nor own
    they are the ones from before: all of repos/ and wt/, read-write. Raises SandboxRefused."""
    if not (box or own): return [f"{AGENT_ROOT}/repos", f"{AGENT_ROOT}/wt"], []
    unit = f"{prefix}-{id}"
    if own and not in_agent_root(os.path.normpath(str(wt or "/"))): return [], []   # works in its own /tmp (the pool usage read)
    repo = unit_repo(id, prefix)
    if not repo: raise SandboxRefused(f"unit {unit}: neither its queue row nor its name gives a repo of repos.json, so no clone is bound")
    clone = own_bind(agent_repo_path(repo), f"{AGENT_ROOT}/repos", f"unit {unit}: the clone")
    if prefix == "bqv": return [], [clone]
    mine = own_bind(wt, f"{AGENT_ROOT}/wt", f"unit {unit}: the worktree")
    if box: return [mine], [clone]
    return [clone, mine], [own_bind(clone + "/.git/hooks", clone, f"unit {unit}: the hooks folder"),
                           own_bind(clone + "/.git/config", clone, f"unit {unit}: the git config", "file")]
def box_safe(entries):
    """queue-20: bind entries (`[-]source[:target[:options]]`) without any whose source, as written or with its links resolved,
    is the agent home, inside it, or a folder that holds it (such as /home)."""
    def shows_home(e):
        src = os.path.normpath(str(e).lstrip("-+").split(":", 1)[0] or "/")
        return any(path_inside(s, AGENT_HOME) or path_inside(AGENT_HOME, s) for s in (src, os.path.realpath(src)))
    return [e for e in entries if not shows_home(e)]
def box_extra(props):
    """queue-20: agent_user.extra_properties as a box unit takes them: without BOX_DROP_KEYS (they load secrets) and without binds of the agent home."""
    out = []
    for p in props:
        k, _, v = str(p).partition("=")
        if k.strip() in BOX_DROP_KEYS: continue
        if k.strip() in ("BindPaths", "BindReadOnlyPaths"):
            keep = box_safe(v.split())
            if not keep: continue
            p = f"{k.strip()}=" + " ".join(keep)
        out.append(p)
    return out
def cache_binds(entries, what):
    """PR-BQ-B: build-cache binds (`source` or `source:target`) of a box unit, read-only. Each side is a plain absolute path, no source
    lies under AGENT_ROOT or shows the agent home, and a target is only ever node_modules of the unit's own checkout."""
    for e in entries:
        src, _, dst = str(e).partition(":")
        if not BIND_PATH_RE.fullmatch(src) or os.path.normpath(src) != src or path_inside(src, AGENT_ROOT) or not box_safe([src]) \
           or (":" in str(e) and dst != "/tmp/wt/node_modules"): raise SandboxRefused(f"{what}: {str(e)[:200]!r} is not a build-cache bind")
    return list(entries)
def sandbox_cmd(id, wt, cmd, prefix="bqa", etherscan=False, claude_dir=None, codex_home=None, ro_binds=()):
    """cmd wrapped as a transient system service that runs as bark-agent (see above). Unit: <prefix>-<id>.service.
    queue-20: a box unit (bqs, bqv) gets no token and only its own item's paths; see the block above.
    queue-65: codex_home makes it a codex unit (see CODEX_HOME_AGENT below).
    PR-BQ-B: ro_binds are build-cache entries, for a box unit only (cache_binds); without any the unit is the one from before."""
    # queue-60: claude_dir is a second Claude pool's config_dir.
    # It replaces the token file: the unit gets only that path.
    # The path goes in as CLAUDE_CONFIG_DIR; the token names are unset.
    # So Claude uses the account logged in there.
    # Nothing in the folder is read.
    if prefix not in UNIT_PREFIXES: raise SandboxRefused(f"unit {prefix}-{id}: unknown unit kind {str(prefix)[:20]!r}")
    if claude_dir is not None and pool_dir_fault(claude_dir): raise ValueError("not a Claude pool config_dir: " + pool_dir_fault(claude_dir))
    if codex_home is not None and (codex_home != CODEX_HOME_AGENT or prefix != "bqa" or claude_dir is not None):
        raise SandboxRefused(f"unit {prefix}-{id}: a codex login is only ever {CODEX_HOME_AGENT}, for an agent unit (bqa) with no Claude login")
    if ro_binds and prefix not in BOX_PREFIXES: raise SandboxRefused(f"unit {prefix}-{id}: only a setup or gate unit gets a build-cache bind")
    ro_binds = cache_binds(ro_binds, f"unit {prefix}-{id}")
    cfg = SETTINGS.get("agent_user", {})
    box = prefix in BOX_PREFIXES and box_least_privilege()
    if box and claude_dir is not None: raise SandboxRefused(f"unit {prefix}-{id}: a box unit never gets a Claude login")
    rw, ro_own = unit_binds(id, wt, prefix, box, prefix == "bqa" and own_worktree_only())   # before any token is read or copied
    # queue-28 (Q8 A): with agent_user.readonly_token on, a unit loads only the runner's checked copies of its token files
    # (agent_env_files: the read-only GitHub token, never the write token); a failed check raises AgentTokenRefused, so no unit starts.
    # Off (the default), the unit is the one from before, word for word. queue-20: a box unit loads none, so it needs no check.
    # queue-65: a codex unit loads no Claude token either (claude.env is not its login).
    # queue-65b (owner decision, 20 Dec 2026): every other unit that binds the agent home (not a box unit, which never sees it)
    # gets InaccessiblePaths on CODEX_HOME_AGENT, so the codex login is out of reach even of a script that gets past the
    # agents' text deny rules. The leading "-" lets the unit start before T3's one-time login makes the folder.
    claude_env = claude_dir is None and codex_home is None
    if box: envf = []
    elif token_cfg()["on"]: envf = agent_env_files(claude=claude_env)
    else: envf = ([CLAUDE_ENV_AGENT] if claude_env else []) + [TOKEN_LEGACY]
    tdir = agent_tmpdir(id)
    subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, tdir], cwd="/", capture_output=True)
    ro = cfg.get("ro_paths", SANDBOX_RO_DEFAULT)
    home = "/tmp" if box else f"/home/{AGENT_USER}"
    binds = ([] if box else [f"/home/{AGENT_USER}"]) + rw + ([] if codex_home is not None else [f"{tdir}:/tmp"]) + ([] if box else [f"{HOME}/reports"])
    props = ["User=" + AGENT_USER, "Group=" + AGENT_USER, "WorkingDirectory=" + wt, "NoNewPrivileges=yes", "PrivateDevices=yes",
             "ProtectSystem=strict", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes", "ProtectProc=invisible",
             "TemporaryFileSystem=" + " ".join(SANDBOX_HIDDEN),
             "BindPaths=" + " ".join(binds),
             "BindReadOnlyPaths=" + " ".join((box_safe(ro) if box else list(ro)) + ro_own),
             f"TemporaryFileSystem={HOME}/state {HOME}/logs",
             *([] if box or codex_home is not None else ["InaccessiblePaths=-" + CODEX_HOME_AGENT]),
             f"Environment=HOME={home} USER={AGENT_USER} PATH=/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/tmp LANG=C.UTF-8 BQ_ITEM={id} NODE_COMPILE_CACHE={NODE_COMPILE_CACHE}",
             *["EnvironmentFile=" + p for p in envf],
             "RuntimeMaxSec=" + str(SETTINGS["agent_timeout_min"] * 60 + 120),
             *(BOX_CPU_PROPS if prefix in BOX_PREFIXES else AGENT_CPU_PROPS)] + (box_extra if box else list)(
                 (no_box_priority if prefix in BOX_PREFIXES else list)(cfg.get("extra_properties", [])))
    # BARK_TEST_CONCURRENCY: scripts/with-tmpdir.mjs rewrites --test-concurrency to this value (default 4).
    # Agent units match agent_cpus; verify units match the verify CPU budget.
    conc = unit_cpu_budget(id, prefix)
    if conc: props.append(f"Environment=BARK_TEST_CONCURRENCY={conc}")
    if claude_dir is not None: props += ["Environment=CLAUDE_CONFIG_DIR=" + claude_dir, "UnsetEnvironment=" + " ".join(CLAUDE_TOKEN_VARS)]
    if codex_home is not None:
        # queue-65: the ChatGPT login in codex_home is the only one codex may use; an API key would bill OpenAI API spend instead
        props += ["TemporaryFileSystem=/tmp:mode=1777", "Environment=CODEX_HOME=" + codex_home, "UnsetEnvironment=" + " ".join(CODEX_KEY_VARS + CLAUDE_TOKEN_VARS)]
        cmd = CODEX_STDIN_CLOSED + list(cmd)
    if etherscan and not box and os.path.exists(ETHERSCAN_ENV): props.append("EnvironmentFile=" + ETHERSCAN_ENV)
    it_ = next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
    if cfg.get("programs_enabled") and it_ and cfg.get("exclude_areas_re") and re.search(cfg["exclude_areas_re"], it_.get("areas", "")):
        pt = cfg.get("programs_toolchain", {})   # Rust/Solana/Anchor read-only from bark's install; CARGO_HOME is per item (/tmp is the item's own folder)
        props += ["BindReadOnlyPaths=" + " ".join((box_safe if box else list)(pt.get("ro", PROGRAMS_RO_DEFAULT))),
                  "Environment=" + " ".join(pt.get("env", ["RUSTUP_HOME=/home/bark/.rustup", "CARGO_HOME=/tmp/cargo-home", "PATH=/home/bark/.cargo/bin:/home/bark/.local/share/solana/install/active_release/bin:/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin"]))]
    if ro_binds: props.append("BindReadOnlyPaths=" + " ".join(ro_binds))
    if box: props.append("UnsetEnvironment=" + " ".join(BOX_UNSET))   # last, and systemd applies it after every Environment= anyway
    out = ["sudo", "-n", "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec", f"--unit={prefix}-{id}"]
    for pr in props: out += ["-p", pr]
    return out + ["--"] + list(cmd)
TEST_CONCURRENCY_MAX = 8   # BLOOM scripts/test-concurrency.mjs clamps BARK_TEST_CONCURRENCY to 1..8
VC_CPU_HELD = {}   # verify-<id> -> the CPUs reserved for that check when it was admitted
def vc_cpu_want():
    """CPUs one verify check asks for now: verified_cache.cpus (default 4), held to TEST_CONCURRENCY_MAX and the host's CPUs.
    Never 0, so verify checks always have a capacity limit."""
    vc = SETTINGS.get("verified_cache")   # read once: a settings reload may replace or drop it
    vc = vc if isinstance(vc, dict) else {}
    try: k = int(vc.get("cpus", 4))
    except (TypeError, ValueError, OverflowError): k = 4
    if k <= 0: k = 4
    return max(1, min(k, TEST_CONCURRENCY_MAX, os.cpu_count() or 1))
def unit_cpu_budget(id, prefix):
    """The CPU count one unit is pinned to and the test concurrency it gets: one number for both. Agent lanes: agent_cpus.
    Verify units (bqv-verify-*): the budget reserved at admission, else vc_cpu_want(). Both are held to TEST_CONCURRENCY_MAX, so the
    affinity and the test workers agree. 0: no limit (other units, agent_cpus 0 or unset, or an agent budget of the whole host)."""
    try:
        if prefix == "bqv" and str(id).startswith("verify-"): return VC_CPU_HELD.get(str(id)) or vc_cpu_want()
        elif prefix == "bqa": k = int(SETTINGS.get("agent_cpus", 0) or 0)
        else: return 0
    except (TypeError, ValueError, OverflowError): return 0
    n = os.cpu_count() or 1
    if k <= 0 or k >= n: return 0
    return min(k, TEST_CONCURRENCY_MAX)
def stop_unit(unit):
    subprocess.run(["sudo", "-n", "systemctl", "stop", unit if unit.endswith(".service") else unit + ".service"], cwd="/", capture_output=True, timeout=120)
# ---------- the codex unit (queue-65; owner 19 Dec 2026 17:26, Money/ToS Gate #3) ----------
# Codex lanes use Charlie's ChatGPT 100 Pro login, made once as bark-agent into CODEX_HOME_AGENT (the howto). A codex unit is a
# bqa unit with three differences: CODEX_HOME points at that folder; every API-key name is unset, so codex can never fall back
# to paid API use (it reads OPENAI_API_KEY and CODEX_API_KEY) and no Claude token is loaded; and stdin is /dev/null inside the
# unit, because `codex exec` appends a piped stdin to the prompt. The runner never opens anything in that folder: auth.json is
# read and refreshed by codex alone.
CODEX_HOME_AGENT = f"/home/{AGENT_USER}/.codex"
CODEX_KEY_VARS = ("OPENAI_API_KEY", "CODEX_API_KEY")
CODEX_STDIN_CLOSED = ["/bin/sh", "-c", 'exec "$@" </dev/null', "bq-codex"]

# ---------- agent tokens (queue-28; owner Q8 A, Charlie 10 Dec 2026 ~13:00) ----------
# Agent sessions hold only a read-only GitHub token; the write token stays only with the runner's own push step (push by
# bundle, bqlib/models.py bundle_push). Charlie's condition (verbatim): "the write token must be stored where agent sessions
# cannot read it, otherwise A changes nothing". The switch is agent_user.readonly_token, default false; until T3 turns it on,
# nothing changes.
# No token value, digest or base64 form ever reaches a log line, a STATUS reason, an exception text or a command line:
# the texts below name paths only. Deploy and rollback: docs/howto.d/queue-28-readonly-agent-token.md.
AGENT_HOME = f"/home/{AGENT_USER}"
AGENT_CONF = f"{AGENT_HOME}/.config/{AGENT_USER}"
CLAUDE_ENV_AGENT = f"{AGENT_CONF}/claude.env"
TOKEN_LEGACY = f"{AGENT_CONF}/github.env"   # where the write token lived before Q8; bark-agent-git sources it
TOKEN_RO_DEFAULT = f"{AGENT_CONF}/github-ro.env"
TOKEN_WRITE_DEFAULT = "/home/bark/.config/bark/push-github.env"
AGENT_ENV_DEFAULT = "/home/bark/.config/bark/agent-env"   # the runner's checked copies of the files a unit loads
TOKEN_SCAN_DEFAULT = (TOKEN_LEGACY, f"{AGENT_HOME}/.git-credentials", f"{AGENT_HOME}/.config/gh/hosts.yml")
SANDBOX_HIDDEN = ("/home", "/srv")   # TemporaryFileSystem= of every unit: below these, only the binds show through
TOKEN_RE = re.compile(r"[A-Za-z0-9_]{20,255}")   # GitHub token alphabet; nothing that could end a header or a line
TOKEN_FILE_MAX = 64 * 1024
class AgentTokenRefused(RuntimeError):
    """queue-28: a token file fails a Q8 check, so no agent unit starts (or the push stops). The text names paths, never values."""
def token_cfg():
    """The queue-28 settings under agent_user, with their defaults. Any true value of readonly_token counts as on."""
    c = SETTINGS.get("agent_user") or {}
    return {"on": bool(c.get("readonly_token")), "ro": str(c.get("token_ro_file") or TOKEN_RO_DEFAULT),
            "write": str(c.get("token_write_file") or TOKEN_WRITE_DEFAULT), "env_dir": str(c.get("agent_env_dir") or AGENT_ENV_DEFAULT),
            "scan": [str(p) for p in (c.get("token_scan_files") or TOKEN_SCAN_DEFAULT)]}
def sandbox_required():
    """queue-28 (Q8 A point 3): agent_user.require_sandbox. While on, no agent, setup or later-gate run starts as bark."""
    return bool((SETTINGS.get("agent_user") or {}).get("require_sandbox"))
def sandbox_bind_sources():
    """Every host path an agent unit binds (sandbox_cmd): its BindPaths, the read-only list, the programs toolchain and the binds
    in extra_properties, plus the queue home. A `-` (optional) prefix and a `:target` suffix are dropped."""
    c = SETTINGS.get("agent_user") or {}
    out = [AGENT_HOME, f"{AGENT_ROOT}/repos", f"{AGENT_ROOT}/wt", f"{AGENT_ROOT}/tmp", HOME, f"{HOME}/reports"]
    out += list(c.get("ro_paths", SANDBOX_RO_DEFAULT)) + list((c.get("programs_toolchain") or {}).get("ro", PROGRAMS_RO_DEFAULT))
    for p in c.get("extra_properties", []):
        k, _, v = str(p).partition("=")
        if k.strip() in ("BindPaths", "BindReadOnlyPaths"): out += v.split()
    return [s for s in (str(e).lstrip("-+").split(":", 1)[0] for e in out) if s]
def runner_private_fault(path, what):
    """Why `path` is not a place no agent sandbox sees, or "": it must be absolute, below /home or /srv (which every unit hides)
    and below no bind. Links are resolved first, so a link into a bind counts as in it."""
    if not os.path.isabs(path): return f"{what} {path!r} is not an absolute path"
    real = os.path.realpath(path)
    if not any(path_inside(real, h) for h in SANDBOX_HIDDEN): return f"{what} {path} is outside {' and '.join(SANDBOX_HIDDEN)}, so agent sandboxes can see it"
    bound = next((b for b in sandbox_bind_sources() if path_inside(real, os.path.realpath(b))), None)
    return f"{what} {path} is inside {bound}, which agent sandboxes bind" if bound else ""
def env_token(data, key="GH_TOKEN"):
    """The value of the last `GH_TOKEN=` line of an environment file (systemd and sh both let the last one win), quotes dropped;
    None if no such line exists or its value is not token-shaped: fail closed."""
    val = None
    for raw in (data or b"").decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.startswith("export "): line = line[7:].lstrip()
        k, eq, v = line.partition("=")
        if eq and k.strip() == key:
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"": v = v[1:-1]
            val = v
    return val if val is not None and TOKEN_RE.fullmatch(val) else None
def _same(a, b): return hmac.compare_digest(hashlib.sha256(a).digest(), hashlib.sha256(b).digest())
def as_agent(args, timeout=30):
    """A command as bark-agent through `sudo -n -u` (bytes out). It never raises: a failure comes back as returncode 1."""
    try: return subprocess.run(["sudo", "-n", "-u", AGENT_USER, "--"] + [str(a) for a in args], cwd="/", capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e: return subprocess.CompletedProcess(args, 1, b"", type(e).__name__.encode())
def read_as_agent(path):
    """The bytes of `path` as bark-agent reads them (at most TOKEN_FILE_MAX + 1); None if it cannot read them. A file in the agent's
    reach is read with the agent's rights only, so a link it planted to a file of the runner yields nothing."""
    r = as_agent(["head", "-c", str(TOKEN_FILE_MAX + 1), "--", path])
    return r.stdout if r.returncode == 0 and isinstance(r.stdout, bytes) else None
AGENT_CONF_SCAN_MAX = 100
def agent_conf_files():
    """Every regular file directly in the agent's config folder (AGENT_CONF), listed as bark-agent, so a stray copy such as
    github.env.bak-<date> is scanned too. A folder bark-agent cannot see lists nothing. A failed listing, or more than
    AGENT_CONF_SCAN_MAX files in it, raises AgentTokenRefused (fail closed). Names are shown printable in a refusal."""
    r = as_agent(["sh", "-c", 'test -d "$1" || exit 0; exec find "$1" -maxdepth 1 -type f -print0', "sh", AGENT_CONF])
    if r.returncode != 0 or not isinstance(r.stdout, bytes):
        raise AgentTokenRefused(f"could not list {AGENT_CONF} as {AGENT_USER}, so it cannot check that no copy of the write token is left there")
    out = sorted(os.fsdecode(x) for x in r.stdout.split(b"\0") if x)
    if len(out) > AGENT_CONF_SCAN_MAX: raise AgentTokenRefused(f"{AGENT_CONF} holds more than {AGENT_CONF_SCAN_MAX} files, too many to check for the write token")
    return out
def push_token():
    """(token, file bytes) of the write token file after the Q8 checks pass; else it raises AgentTokenRefused:
    - it is in no agent sandbox (runner_private_fault);
    - a regular file, not a link, owned by the runner's user, with mode 0600 or stricter;
    - its last GH_TOKEN line holds a token-shaped value."""
    path = token_cfg()["write"]
    fault = runner_private_fault(path, "the write token file")
    if fault: raise AgentTokenRefused(fault)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode): raise AgentTokenRefused(f"the write token file {path} is not a regular file (a link or a folder)")
        if st.st_uid != os.getuid(): raise AgentTokenRefused(f"the write token file {path} is not owned by the runner's user")
        if st.st_mode & 0o077: raise AgentTokenRefused(f"the write token file {path} has mode {oct(stat.S_IMODE(st.st_mode))}; it must be 0600")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f: data = f.read(TOKEN_FILE_MAX + 1)
    except FileNotFoundError: raise AgentTokenRefused(f"the write token file {path} is missing") from None
    except OSError as e: raise AgentTokenRefused(f"the write token file {path} cannot be read ({type(e).__name__})") from None
    tok = env_token(data) if len(data) <= TOKEN_FILE_MAX else None
    if not tok: raise AgentTokenRefused(f"the write token file {path} holds no GH_TOKEN=<token> line")
    return tok, data
def agent_token_check(claude=False):
    """queue-28 point 1: the checks before any agent unit starts while readonly_token is on. Returns {"ro": bytes, "claude": bytes}
    (claude only when asked) as bark-agent read them; raises AgentTokenRefused (paths only, never a value or digest) when:
    - the write token file fails push_token (in a sandbox bind, a link, not 0600, no token);
    - bark-agent can read the write token file on the host (bark-agent-git runs there unsandboxed);
    - the read-only token file is missing or bark-agent cannot read it, is byte-identical to the write file, holds no token,
      or holds the write token;
    - a file bark-agent can read in token_scan_files (by default github.env, ~/.git-credentials, gh's hosts.yml of bark-agent)
      or directly in its config folder (agent_conf_files: a backup copy, say) still holds the write token; with claude, the
      agent's claude.env is unreadable or holds it."""
    c = token_cfg()
    tok, wdata = push_token(); wtok = tok.encode()
    fault = runner_private_fault(c["env_dir"], "agent_user.agent_env_dir")
    if fault: raise AgentTokenRefused(fault)
    probe = as_agent(["sh", "-c", 'if test -r "$1"; then echo yes; else echo no; fi', "sh", c["write"]]).stdout
    probe = probe.strip() if isinstance(probe, bytes) else b""
    if probe == b"yes": raise AgentTokenRefused(f"{AGENT_USER} can read the write token file {c['write']}; it must be stored where agent sessions cannot read it")
    if probe != b"no": raise AgentTokenRefused(f"could not check as {AGENT_USER} whether it can read the write token file (sudo -n -u {AGENT_USER} failed)")
    ro = read_as_agent(c["ro"])
    if ro is None: raise AgentTokenRefused(f"the read-only token file {c['ro']} is missing or not readable as {AGENT_USER}")
    if len(ro) > TOKEN_FILE_MAX: raise AgentTokenRefused(f"the read-only token file {c['ro']} is larger than {TOKEN_FILE_MAX} bytes")
    if _same(ro, wdata): raise AgentTokenRefused(f"the read-only token file {c['ro']} is byte-identical to the write token file {c['write']}")
    rtok = env_token(ro)
    if not rtok: raise AgentTokenRefused(f"the read-only token file {c['ro']} holds no GH_TOKEN=<token> line")
    if _same(rtok.encode(), wtok) or wtok in ro: raise AgentTokenRefused(f"the read-only token file {c['ro']} holds the write token")
    for p in dict.fromkeys(c["scan"] + [TOKEN_LEGACY] + agent_conf_files()):
        d = read_as_agent(p)   # None: bark-agent cannot read it, or it is gone; then no agent session can read it either
        if d is not None and wtok in d:
            raise AgentTokenRefused(f"the write token is still in {p if p.isprintable() else ascii(p)}, which {AGENT_USER} can read; keep it only in {c['write']}")
    out = {"ro": ro}
    if claude:
        cd = read_as_agent(CLAUDE_ENV_AGENT)
        if cd is None or len(cd) > TOKEN_FILE_MAX: raise AgentTokenRefused(f"{CLAUDE_ENV_AGENT} is missing or not readable as {AGENT_USER}")
        if wtok in cd: raise AgentTokenRefused(f"{CLAUDE_ENV_AGENT} holds the write token")
        out["claude"] = cd
    return out
def _write_private(path, data):
    """Write `data` to `path` (mode 0600) through a fresh file and a rename, unless it already holds exactly that."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            if f.read(TOKEN_FILE_MAX + 2) == data: return path
    except OSError: pass
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="." + os.path.basename(path) + ".")
    try:
        with os.fdopen(fd, "wb") as f: f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try: os.remove(tmp)
        except OSError: pass
        raise
    return path
def agent_env_files(claude=True):
    """queue-28: the EnvironmentFile= paths of an agent unit while readonly_token is on: the runner's own copies, in
    agent_user.agent_env_dir (mode 700, in no sandbox), of the agent's claude.env (when the unit loads it) and of the read-only
    token file, written from the bytes agent_token_check read as bark-agent. systemd reads EnvironmentFile= as root and follows
    links; a file in the agent's home could be swapped for a link to the write token between the check and the start, so a
    unit only ever loads a copy that passed the check. GitHub's token comes last, so its GH_TOKEN wins. Raises AgentTokenRefused."""
    got = agent_token_check(claude=claude)
    d = token_cfg()["env_dir"]
    try:
        os.makedirs(d, mode=0o700, exist_ok=True); os.chmod(d, 0o700)
        return [_write_private(os.path.join(d, n), got[k]) for n, k in (("claude.env", "claude"), ("github-ro.env", "ro")) if k in got]
    except OSError as e: raise AgentTokenRefused(f"the token copies in {d} cannot be written ({type(e).__name__})") from None

# ---------- push by bundle (queue-28, Q8 A point 2) ----------
# The runner's push for an agent worktree never runs git with the write token inside the agent's repository, whose .git/config
# (core.fsmonitor, core.hooksPath, credential.helper, core.sshCommand) the agent controls. bark-agent writes a bundle of the
# branch into the pipe of its own `git bundle create -`; the runner keeps it in its hand-off folder and fetches it into a clean
# bare mirror of its own (hooks off, no fsmonitor, fsck on), checks it there and pushes from there (bqlib/models.py bundle_push).
MIRROR_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "fetch.fsckObjects=true", "-c", "transfer.fsckObjects=true"]
SAFE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SHA_RE = re.compile(r"[0-9a-f]{40}")
def push_branch_ok(branch):
    """A plain branch name the push may write: no leading dash, no `..`, no refs/ prefix and no lock suffix."""
    b = str(branch or "")
    return (bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}", b)) and ".." not in b and "//" not in b and not b.startswith("refs/")
            and not b.endswith(("/", ".", ".lock")) and "/." not in b)
def push_mirror_root(): return str((SETTINGS.get("agent_user") or {}).get("push_mirrors") or P("push-mirrors"))
def push_remote_url(repo): return f"https://github.com/{REPOS[repo]['slug']}.git"
def mirror_env(extra=None):
    """The environment of a mirror git call: the runner's, minus every GIT_* variable (no GIT_DIR, trace or config from the
    caller), no prompt, C messages; `extra` (the push's credential) last."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "SSH_ASKPASS"}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    env.update(extra or {})
    return env
def mirror_git(mirror, *args, env_extra=None, timeout=600):
    """git in the runner's mirror only (`--git-dir`, never an agent path), with MIRROR_SAFE."""
    return subprocess.run(["git", "--git-dir=" + mirror] + MIRROR_SAFE + [str(a) for a in args], cwd="/", env=mirror_env(env_extra),
                          capture_output=True, text=True, timeout=timeout)
def push_mirror(repo):
    """The runner's bare mirror of `repo` (made on first use: `git init --bare` with no template, so no hook files; its own config
    sets hooks off and no fsmonitor) and its hand-off folder. Both mode 700, inside push_mirror_root. Raises OSError."""
    if not SAFE_NAME_RE.fullmatch(str(repo)): raise OSError(f"repo name {str(repo)[:40]!r} is not usable as a folder name")
    root = push_mirror_root()
    for d in (root, os.path.join(root, "handoff")):
        os.makedirs(d, mode=0o700, exist_ok=True); os.chmod(d, 0o700)
    m = os.path.join(root, f"{repo}.git")
    if not os.path.isfile(os.path.join(m, "HEAD")):
        r = subprocess.run(["git", "init", "-q", "--bare", "--template=", m], cwd="/", env=mirror_env(), capture_output=True, text=True, timeout=60)
        if r.returncode != 0: raise OSError(f"git init --bare {m} failed: {' '.join(r.stderr.split())[:160]}")
        for k, v in (("core.hooksPath", "/dev/null"), ("core.fsmonitor", "false"), ("fetch.fsckObjects", "true"), ("gc.autoDetach", "false")):
            mirror_git(m, "config", k, v, timeout=60)
        os.chmod(m, 0o700)
    return m
def mirror_fetch(mirror, url, branch, dest):
    """Fetch refs/heads/<branch> of `url` into `dest` in the mirror. (sha, "") when it is there, ("", "") when the remote has no
    such branch (a new branch), (None, why) when the remote could not be read (fail closed)."""
    f = mirror_git(mirror, "fetch", "-q", "--no-tags", "--no-write-fetch-head", url, f"+refs/heads/{branch}:{dest}")
    if f.returncode == 0:
        sha = mirror_git(mirror, "rev-parse", "--verify", "-q", f"{dest}^{{commit}}").stdout.strip()
        return (sha, "") if SHA_RE.fullmatch(sha) else (None, f"{dest} unreadable after the fetch")
    if mirror_git(mirror, "ls-remote", "--exit-code", url, f"refs/heads/{branch}").returncode == 2:   # 2: reachable, no such ref
        mirror_git(mirror, "update-ref", "-d", dest); return "", ""
    return None, scrub(" ".join(f.stderr.split())[:200]) or f"rc {f.returncode}"
PUSH_USER = "x-access-token"   # GitHub's user name for a token in HTTP basic auth
def push_basic(token): return base64.b64encode(f"{PUSH_USER}:{token}".encode()).decode()
def push_auth_env(token):
    """The process environment that gives one `git push` the write token: an Authorization header for github.com only, through
    GIT_CONFIG_COUNT (never a config file or the command line), every credential helper switched off, no askpass prompt."""
    basic = push_basic(token)
    return {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_1": "Authorization: Basic " + basic,
            "GIT_ASKPASS": "/bin/false"}
def redact_token(text, token):
    """The text without the token or its header form, then scrubbed. Belt and braces: git prints neither."""
    t = str(text or "")
    if token:
        for v in (token, push_basic(token)): t = t.replace(v, "<redacted>")
    return scrub(t)
def agent_bundle(wt, out_path, revs, timeout=900):
    """As bark-agent (bark-agent-git, as for every git command on an agent worktree): `git bundle create -q - <revs>`, its
    stdout written to the runner's own hand-off file `out_path`. bark-agent never gets a path in the runner's folders."""
    args = ["-C", wt, "bundle", "create", "-q", "-"] + list(revs)
    cmd = agent_git_cmd(args) if in_agent_root(wt) else ["git"] + args
    with open(out_path, "wb") as f:
        try: return subprocess.run(cmd, cwd="/", stdout=f, stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired: return subprocess.CompletedProcess(cmd, 124, b"", f"timed out after {timeout} s".encode())
GH_GLOBAL_ARG = ("-R", "--repo", "--hostname")
def gh_refused(cmd):
    """queue-30 (T3 t239/t240): the runner never cancels a workflow run and never dispatches one. True for `gh run cancel`,
    `gh workflow run` (also behind -R/--repo) and a `gh api` call on a run's cancel/force-cancel or a workflow's dispatches path."""
    if not cmd or os.path.basename(str(cmd[0])) != "gh": return False
    words, skip = [], False
    for w in map(str, cmd[1:]):
        if skip: skip = False; continue
        if w in GH_GLOBAL_ARG: skip = True; continue
        if w.startswith("-"): continue
        words.append(w)
    if words[:2] in (["run", "cancel"], ["workflow", "run"]): return True
    return words[:1] == ["api"] and any(re.search(r"/actions/(?:runs/\d+/(?:force-)?cancel|workflows/[^/\s]+/dispatches)\b", w) for w in words)
# queue-30e (T3, 12 Dec 2026 17:40): the one dispatch the runner may send, and only from ci_dispatch_full_once (its sh call sets ci_dispatch):
# exactly `gh workflow run ci.yml -R <owner/repo> --ref <PR branch>`, never on a trunk or integration branch. Every other dispatch
# form (another workflow, inputs, no --ref, gh api .../dispatches) and every cancel stays refused, from every caller.
CI_DISPATCH_WORDS = "workflow run ci.yml".split()
CI_DISPATCH_DENY = ("main", "master", "trunk", "integration")
def gh_dispatch_ok(cmd):
    """queue-30e: True only for the exact shape above with a plain PR branch name (not a trunk of any repo in repos.json, not
    main/master/trunk/integration*, no refs/ prefix, no leading dash, no ..)."""
    c = [str(x) for x in (cmd or [])]
    if len(c) != 8 or c[0] != "gh" or c[1:4] != CI_DISPATCH_WORDS or c[4] != "-R" or c[6] != "--ref": return False
    slug, br = c[5], c[7]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug): return False
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", br) or ".." in br or br.startswith("refs/") or br.endswith("/"): return False
    trunks = set(CI_DISPATCH_DENY) | {str((r or {}).get("trunk") or "main") for r in REPOS.values()}
    return br not in trunks and not br.startswith("integration")
def sh(cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
    if gh_refused(cmd):
        if ci_dispatch and gh_dispatch_ok(cmd):
            log(f"allowed: {' '.join(map(str, cmd))[:200]} (queue-30e: the runner's one ci.yml dispatch on a PR branch)")
        else:
            log(f"refused: {' '.join(map(str, cmd))[:160]} (queue-30: the runner never cancels a workflow run and dispatches only ci.yml on a PR branch, queue-30e)")
            return subprocess.CompletedProcess(cmd, 1, "", "refused by the queue-30 CI policy: the runner never cancels or dispatches a workflow run (queue-30e: only its own ci.yml dispatch on a PR branch)")
    if len(cmd) > 2 and cmd[0] == "git" and cmd[1] == "-C" and in_agent_root(cmd[2]):
        cmd = agent_git_cmd(cmd[1:]); cwd = "/"; env = None   # git on an agent worktree runs as bark-agent (B1)
    if input is None:   # T3 17 Dec: gh never reads the caller's stdin
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
def fixture():
    p = os.environ.get("BQ_FIXTURE_PRS")
    return json.load(open(p)) if p else None
# queue-02 (research-12 F5/F6, owner Q2 8 Dec): the scheduler thread's gh calls are bounded. Each poll may make at most
# settings gh_calls_per_poll of them (open_prs and pr_merged), each with a gh_timeout_seconds timeout instead of sh()'s 300 s,
# so one hung call cannot stall every lane for minutes. A call the budget refuses, or one that fails or times out, is an
# unknown answer, and unknown never lets anything start: an unknown PR list starts nothing in its repo, an unknown merge
# state keeps the dependency waiting.
_gh_budget = {"left": None, "refused": 0}
_gh_note_at = {}
_gh_poll_id = [0]
def gh_budget_reset():
    """Called at the start of every scheduler poll."""
    _gh_budget["left"] = int(SETTINGS.get("gh_calls_per_poll", 20)); _gh_budget["refused"] = 0
    _gh_poll_id[0] += 1
def gh_note(key, msg, every=60):
    """Log msg at most once per `every` seconds per key (the unknown-PR-list reason is logged once a minute)."""
    if time.time() - _gh_note_at.get(key, 0) >= every:
        _gh_note_at[key] = time.time(); log(msg)
def gh_sched(cmd):
    """A gh call made by the scheduler: counted against the poll's budget and given the short timeout. Returns the
    CompletedProcess (a timeout comes back as returncode 124), or None when the poll's budget is used up and gh was not
    called. Callers treat both None and a failure as unknown."""
    if _gh_budget["left"] is not None:
        if _gh_budget["left"] <= 0:
            _gh_budget["refused"] += 1; return None
        _gh_budget["left"] -= 1
    t = int(SETTINGS.get("gh_timeout_seconds", 60))
    try: return sh(cmd, timeout=t)
    except subprocess.TimeoutExpired:
        log(f"gh call timed out after {t} s: {' '.join(cmd[:3])} (counted as unknown)")
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {t} s")
def last_open_prs(repo):
    """The last PR list of repo that was read in full (any age), or None if none was. The brake counts with it while the
    repo's list is unknown; scheduling never does."""
    c = _prcache.get(repo)
    return c[1] if c else None
_prlist_raw = {}   # repo -> (read_at, listed JSON, poll_id): bulk open-PR list, reused only inside the same poll
_PR_URL_RE = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)/?$")
def repo_of_pr_url(url):
    """repos.json name whose slug matches a github.com PR URL, or None."""
    m = _PR_URL_RE.match(str(url or "").strip())
    if not m: return None
    slug = m.group(1).casefold()
    return next((n for n, r in REPOS.items() if isinstance(r, dict) and str(r.get("slug") or "").casefold() == slug), None)
def fetch_open_pr_list(repo):
    """The bulk `gh pr list --state open` of repo, cached gh_poll_seconds. None = unknown. Does not fetch files."""
    fx = fixture()
    if fx is not None: return fx.get("prs", {}).get(repo, [])
    c = _prcache.get(repo)
    if c and time.time() - c[0] < SETTINGS["gh_poll_seconds"]: return c[1]
    raw = _prcache.get(("raw", repo))
    # Reuse the bulk list only inside the same poll (prefetch then open_prs). A later poll re-lists, as before P0.5.
    # Stored in _prcache so tests that clear _prcache also drop the raw list.
    if raw and raw[2] == _gh_poll_id[0] and time.time() - raw[0] < SETTINGS["gh_poll_seconds"]: return raw[1]
    slug = REPOS[repo]["slug"]
    r = gh_sched(["gh", "pr", "list", "-R", slug, "--state", "open", "--limit", "200", "--json", "number,url,headRefOid,baseRefName,headRefName,labels"])
    if r is None or r.returncode != 0:
        if r is not None: log(f"gh pr list failed for {repo}: {r.stderr.strip()[:200]}")
        _prlist_raw.pop(repo, None); _prcache.pop(("raw", repo), None)
        return None
    try: listed = json.loads(r.stdout)
    except ValueError:
        log(f"gh pr list for {repo} returned unreadable output (counted as unknown)")
        _prlist_raw.pop(repo, None); _prcache.pop(("raw", repo), None); return None
    if not isinstance(listed, list):
        _prlist_raw.pop(repo, None); _prcache.pop(("raw", repo), None); return None
    rec = (time.time(), listed, _gh_poll_id[0])
    _prlist_raw[repo] = rec; _prcache[("raw", repo)] = rec
    return listed
def prefetch_open_pr_lists(repos):
    """P0.5: read every needed repo's bulk open-PR list before any per-PR gh pr view or files call of this poll."""
    out = {}
    for r in repos:
        if r in REPOS: out[r] = fetch_open_pr_list(r)
    return out
def cached_open_urls(repo):
    """URLs of repo's fresh open-PR list (full cache or bulk list), or None when that list is unknown this poll."""
    fx = fixture()
    if fx is not None: return {p.get("url") for p in (fx.get("prs", {}).get(repo) or []) if isinstance(p, dict)}
    c = _prcache.get(repo)
    if c and isinstance(c[1], list) and time.time() - c[0] < SETTINGS["gh_poll_seconds"]:
        return {p.get("url") for p in (c[1] or []) if isinstance(p, dict)}
    raw = _prcache.get(("raw", repo))
    if raw and time.time() - raw[0] < SETTINGS["gh_poll_seconds"]:
        return {p.get("url") for p in (raw[1] or []) if isinstance(p, dict)}
    return None
def pr_listed_open(url):
    """True when a fresh bulk/open list names url; False when that repo's fresh list lacks it; None when the list is unknown."""
    repo = repo_of_pr_url(url)
    if not repo: return None
    urls = cached_open_urls(repo)
    if urls is None: return None
    return url in urls or str(url).rstrip("/") in urls
def open_prs(repo):
    """[{number,url,files}] for open PRs of repo. Cached SETTINGS['gh_poll_seconds']. None = unknown (gh failed, timed out,
    or the poll's gh budget ran out): callers start nothing in the repo. A stale list is not returned in its place (queue-02)."""
    fx = fixture()
    if fx is not None: return fx.get("prs", {}).get(repo, [])
    c = _prcache.get(repo)
    if c and time.time() - c[0] < SETTINGS["gh_poll_seconds"]: return c[1]
    listed = fetch_open_pr_list(repo)
    if listed is None: return None
    slug = REPOS[repo]["slug"]
    read_at = time.time()   # queue-62: the PRs of this list were open when it was read (saved below)
    out = []
    for pr in listed:
        key = (repo, pr["number"], pr["headRefOid"])
        if key not in _prcache:   # a failed files read is not cached, so the next poll tries again (it used to stay unknown for good)
            f = gh_sched(["gh", "api", f"repos/{slug}/pulls/{pr['number']}/files", "--paginate", "--jq", ".[].filename"])
            if f is None or f.returncode != 0: return None
            _prcache[key] = (0, f.stdout.split())
        files = _prcache[key][1]
        out.append({"number": pr["number"], "url": pr["url"], "base": pr["baseRefName"], "head": pr["headRefName"], "files": files,
                    "labels": [l.get("name") for l in (pr.get("labels") or [])]})
    _prcache[repo] = (time.time(), out)
    try: save_open_pr_list(repo, [p["url"] for p in out], read_at)   # queue-62: read by the areas writer of every process
    except (OSError, KeyError, TypeError, ValueError): pass
    return out
def _merged_disk_path(): return P("state", "merged-prs.json")
def _load_merged_disk():
    try:
        data = json.load(open(_merged_disk_path()))
        if isinstance(data, list):
            for u in data:
                if isinstance(u, str): _merged[u] = True
        elif isinstance(data, dict):
            for u, v in data.items():
                if v is True: _merged[u] = True
    except Exception: pass
def _save_merged_disk(url):
    try:
        os.makedirs(P("state"), exist_ok=True)
        cur = []
        try: cur = json.load(open(_merged_disk_path()))
        except Exception: cur = []
        if isinstance(cur, dict): cur = [k for k, v in cur.items() if v is True]
        if not isinstance(cur, list): cur = []
        if url not in cur: cur.append(url)
        tmp = _merged_disk_path() + ".tmp"
        json.dump(cur[-500:], open(tmp, "w")); os.replace(tmp, _merged_disk_path())
    except Exception: pass
def pr_merged(url):
    """True only when GitHub said MERGED. A merged PR stays merged, so True is kept; any other answer (open, closed, gh
    failure, timeout, budget used up) is kept for settings pr_merged_ttl_seconds (120 s) and counts as not merged, so the
    dependency keeps waiting (fail closed). audit 2026-12-08 / research-12 F6: one gh call per dependency per loop.
    P0.5: a PR named by this poll's bulk open list is not merged, so no gh pr view; a persisted MERGED answer is reused."""
    fx = fixture()
    if fx is not None: return fx.get("states", {}).get(url) == "MERGED"
    if not _merged: _load_merged_disk()
    c = _merged.get(url)
    if c is True or (c and time.time() - c < int(SETTINGS.get("pr_merged_ttl_seconds", 120))): return c is True
    if pr_listed_open(url) is True: return False   # still open: not merged, no per-PR view
    r = gh_sched(["gh", "pr", "view", url, "--json", "state", "--jq", ".state"])
    if r is None: return False   # budget used up, gh not asked: not merged for now, and nothing cached, so the next poll asks
    ok = r.returncode == 0 and r.stdout.strip() == "MERGED"
    _merged[url] = True if ok else time.time()
    if ok: _save_merged_disk(url)
    return ok
_merged = {}
_WT_MTIME_SKIP = frozenset(("node_modules", ".git", ".cache"))
def latest_worktree_mtime(wt):
    """Newest mtime under `wt`, or 0 when the path is missing or unreadable. Never raises.
    Heavy static trees (`node_modules`, `.git`, `.cache`) are not walked; the worktree root, `dist/`
    and `package-lock.json` still count so a build or lockfile write resets the inactivity clock."""
    latest = 0.0
    if not wt:
        return latest
    try:
        latest = os.path.getmtime(wt)
    except OSError:
        return 0.0
    if not os.path.isdir(wt):
        return latest
    for extra in ("dist", "package-lock.json"):
        try: latest = max(latest, os.path.getmtime(os.path.join(wt, extra)))
        except OSError: pass
    try:
        for root, dirs, files in os.walk(wt):
            dirs[:] = [d for d in dirs if d not in _WT_MTIME_SKIP]
            for name in files:
                try: latest = max(latest, os.path.getmtime(os.path.join(root, name)))
                except OSError: pass
            for name in dirs:
                try: latest = max(latest, os.path.getmtime(os.path.join(root, name)))
                except OSError: pass
    except OSError:
        pass
    return latest
def kill_group(pid):
    """Stop an agent and everything it started (test runs, builds): TERM, then KILL after 10 seconds."""
    try: os.killpg(pid, signal.SIGTERM)
    except Exception: return
    for _ in range(20):
        time.sleep(0.5)
        try: os.killpg(pid, 0)
        except Exception: return
    try: os.killpg(pid, signal.SIGKILL)
    except Exception: pass

# ---------- git helpers ----------
def git(wt, *a, check=False): 
    r = sh(["git", "-C", wt] + list(a))
    if check and r.returncode != 0: raise RuntimeError(f"git {' '.join(a)}: {r.stderr.strip()[:300]}")
    return r
PY_CACHE_DIR = "__pycache__"
def stray_files(wt):
    """queue-17 (rev-bq-05 bq5-003; T3 9 Dec late: the runner ignores Python cache folders in its stray-file check). The paths
    that make the tree differ from its commit, read with `git status --porcelain -z --untracked-files=all`: every tracked change,
    and every untracked file that is not ignored, except a file inside a `__pycache__` folder. Python writes those next to
    each module a test imports, so counting them would mark every BLOOM tree dirty. Returns None when git status fails, and
    callers then fail closed. `--no-optional-locks` means the read never takes the index lock that an agent may hold."""
    r = git(wt, "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=all")
    if r.returncode != 0: return None
    out, parts, i = [], (r.stdout or "").split("\0"), 0
    while i < len(parts):
        e = parts[i]; i += 1
        if len(e) < 4: continue
        if "R" in e[:2] or "C" in e[:2]: i += 1   # -z lists a rename's (or copy's) source path next
        if e[:2] == "??" and PY_CACHE_DIR in e[3:].split("/")[:-1]: continue
        out.append(e[3:])
    return out
def is_dirty(wt):
    """True when the tree is not exactly its commit: a tracked change, or, since queue-17 (bq5-003), an untracked file that is
    neither ignored nor a Python cache (stray_files). A review of a tree holding a file the PR lacks (a forgotten `git add`) is
    then recorded `dirty:` and never binds the green label. True as well when git status fails (fail closed)."""
    if DRY: return False
    s = stray_files(wt)
    return s is None or bool(s)
_prn = [900]
def pr_comment(url, text_file):
    if DRY or not url: return
    r = sh(["gh", "pr", "comment", url, "--body-file", text_file])
    if r.returncode != 0: log(f"pr comment failed on {url}: {r.stderr.strip()[:200]}")
OWNER_OK_RE = re.compile(r"^owner (20\d\d-\d\d-\d\d)\b")
def owner_ok(id):
    """rev-bq-04 bq4-007: state/<id>/owner-approved counts only when it cites a dated owner decision (8 Dec 23:10 rule).
    queue-23 (owner t183u, 10 Dec 2026): it lifts the review-binding check and the P4/M10 Fable hold at label time, never CI."""
    # queue-17 (rev-bq-05 bq5-004): the date must be a real calendar day. It may be at most one day ahead (time zones).
    # So a typo such as `owner 2099-99-99` does not count.
    m = OWNER_OK_RE.match((sget(id, "owner-approved") or "").strip())
    if not m: return False
    try: day = datetime.date.fromisoformat(m.group(1))
    except ValueError: return False
    return day <= datetime.date.today() + datetime.timedelta(days=1)
WAIVE_GATES_RE = re.compile(r"^[ \t]*waive-gates:[ \t]*(.*)$", re.M)
def owner_waived_gates(id):
    """queue-23 (owner t183u, 10 Dec 2026): the CI gates the owner waived for this item, from lines `waive-gates: <gate>[, <gate>]`
    in state/<id>/owner-approved. Only under a dated owner decision (owner_ok); exact gate names, as check-all names them in the log."""
    if not owner_ok(id): return set()
    return {g.strip() for line in WAIVE_GATES_RE.findall(sget(id, "owner-approved") or "") for g in line.split(",") if g.strip()}
def waiver_tag(waived):
    """State-key suffix for a CI result worked out under owner waivers, so adding or removing a waiver never reuses an old result."""
    return f"-w{zlib.crc32(','.join(sorted(waived)).encode()):08x}" if waived else ""
def known_red_tag():
    """queue-17 (rev-bq-05 bq5-012): a fingerprint of settings known_trunk_red_gates and known_trunk_red_lines. A CI answer is
    kept with the fingerprint it was worked out under (state/<id>/ci-<head12>...known) and is not reused under other lists, for
    example after T3 empties the list or the trunk line moves. The key is unchanged, so `rm state/<id>/ci-<head12>*`
    still clears both files."""
    lists = [SETTINGS.get("known_trunk_red_gates", []), SETTINGS.get("known_trunk_red_lines", {})]
    return f"k{zlib.crc32(json.dumps(lists, sort_keys=True, default=str).encode()):08x}"
PR_FILES_API_MAX = 3000   # GitHub lists at most 3,000 files of a PR; a list that long may be cut, so it counts as unknown
_pr_files_cache = {}       # (pr url, head) -> (time, files, base); definite answers only
# queue-37 (rev-bq-08 L2): the dict key stays (url, head), as tests/test_bqueue.py and tests/test_fable_pace.py pin it, and the
# value carries the base (baseRefOid) the list was read against. A hit counts only under that base: pr_changed_files checks it
# again after gh_poll_seconds, and the label step (pr_files_note_base) checks it with the pr_info read it already made.
def _pr_files_uncached(url, info=None):
    """The PR's changed files, or None when unknown. `gh pr diff` refuses PRs over 300 files (HTTP 406); those are read from
    the paginated files API instead (rev-bq-07 bq7-002). queue-37 (rev-bq-08 L1): an exit-0 empty list gives None (money,
    fail closed, and the caller caches nothing) when GitHub reports changed files for the PR, reports a count that is not a
    whole number of 0 or more, or cannot be read. `info` is the pr_info read the caller made; without one it is read here.
    A readable answer with no changedFiles field (an older gh) keeps the empty list, as before queue-37 (tests/test_bqueue.py
    pins that reading at its bq1-002 label probes)."""
    try: r = sh(["gh", "pr", "diff", url, "--name-only"], timeout=120)
    except subprocess.TimeoutExpired: log(f"P4: gh pr diff timed out for {url}; changed files unknown"); return None
    if r.returncode == 0:
        files = [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
        if files: return files
        if info is None:
            try: info = pr_info(url)
            except subprocess.TimeoutExpired: info = None
        if not isinstance(info, dict) or not info:
            log(f"P4: gh pr diff listed no files for {url}, and the PR's file count cannot be read; its changed files are unknown"); return None
        n = info.get("changedFiles", 0)
        if type(n) is int and n == 0: return []
        log(f"P4: gh pr diff listed no files for {url}, but GitHub reports {n!r} changed files; changed files unknown"); return None
    err = (r.stderr or "") + (r.stdout or "")
    if not re.search(r"HTTP 406|too_large|maximum number of files|diff exceeded", err, re.I):
        log(f"P4: gh pr diff failed for {url}: {err.strip()[:160]}; changed files unknown"); return None
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)", url)
    if not m: return None
    try: a = sh(["gh", "api", "--paginate", f"repos/{m.group(1)}/pulls/{m.group(2)}/files?per_page=100", "--jq", ".[].filename"], timeout=300)
    except subprocess.TimeoutExpired: log(f"P4: files API timed out for {url}; changed files unknown"); return None
    if a.returncode != 0: log(f"P4: files API failed for {url}: {(a.stderr or '').strip()[:160]}; changed files unknown"); return None
    files = [x.strip() for x in (a.stdout or "").splitlines() if x.strip()]
    if not files or len(files) >= PR_FILES_API_MAX:
        log(f"P4: files API gave {len(files)} files for {url}; changed files unknown"); return None
    return files
def _cached_base(c):
    """The base a cache entry was read against, or None (an entry written without one is never taken as checked)."""
    return c[2] if len(c) > 2 and c[2] else None
def pr_files_note_base(url, base):
    """queue-37 (rev-bq-08 L2): the caller has just read the PR's base from GitHub (the label step's pr_info). A list cached
    for this PR against another base is dropped, so the next pr_changed_files reads the files again at once (for a
    retargeted PR). A list read against this base counts as checked now (no second gh call for the base). No base given: no change."""
    if not url or not base: return
    for k, v in list(_pr_files_cache.items()):
        if k[0] != url: continue
        if _cached_base(v) == base: _pr_files_cache[k] = (time.time(), v[1], base)
        else:
            del _pr_files_cache[k]; log(f"P4: {url} base is {base[:12]} now, not the one its cached file list was read against; files read again")
def pr_changed_files(id, head=None):
    """rev-bq-05 bq5-001: the files the item's PR really changes (a broad declared area can hide money paths).
    [] when the item has no PR yet; None when unknown (gh error, timeout, list too long, GitHub not at `head`). Every caller treats None as money
    (rev-bq-07 bq7-002, bq6-003, rf7-001: fail closed). A definite answer is cached for the run, per PR head: `head` (the
    label step passes the PR head), else the runner's last push, so a fix push makes the next call read the files again (rf7-003).
    queue-37 (rev-bq-08 L2): and per PR base. A list older than gh_poll_seconds counts only while GitHub still reports the base
    it was read against (one pr_info read); a retargeted PR, or an unreadable base, reads the files again."""
    url = sget(id, "pr")
    if not url or DRY: return []
    head = head or sget(id, "pushed-sha") or ""
    c = _pr_files_cache.get((url, head))
    if c and time.time() - c[0] < SETTINGS["gh_poll_seconds"]: return list(c[1])
    if not head:
        files = _pr_files_uncached(url)
        if files is not None: _pr_files_cache[(url, head)] = (time.time(), files, None)
        return files
    if c:
        _h, b = _pr_ref(url)
        if b and b == _cached_base(c):
            _pr_files_cache[(url, head)] = (time.time(), c[1], b); return list(c[1])
        log(f"P4: {url} base is {b[:12] or 'unknown'}, its cached file list was read against {(_cached_base(c) or 'no base')[:12]}; files read again")
        del _pr_files_cache[(url, head)]
    # queue-22 review: `gh pr diff` lists the files at whatever head GitHub has for the PR right now, which can still be the old
    # head just after a push. The list counts (and is cached under `head`) only when GitHub reports `head` before and after the read.
    # queue-37 (rev-bq-08 L2): and the same base before and after, which the entry keeps.
    for n in range(PR_HEAD_TRIES):
        if n: time.sleep(PR_HEAD_WAIT)
        info = _pr_view(url)
        h0, b0 = _ref_of(info)
        if h0 != head: continue
        files = _pr_files_uncached(url, info)
        if files is None: return None
        if _pr_ref(url) == (head, b0):
            _pr_files_cache[(url, head)] = (time.time(), files, b0); return list(files)
    log(f"P4: {url} is not at head {head[:12]} on GitHub yet, or its base moved during the read; its changed files are unknown"); return None
PR_HEAD_TRIES, PR_HEAD_WAIT = 3, 5   # GitHub usually shows a push within seconds
_pr_renames_cache = {}     # (pr url, head) -> the old paths of renamed files; definite answers only
PR_RENAME_FROM_RE = re.compile(r"^rename from (.+?)\r?$", re.M)   # git's extended header; a diff body line starts with " ", "+" or "-"
def pr_renamed_from(url, head):
    """queue-45 review: the old path of every file the PR renames, read from the full `gh pr diff` (its `rename from` headers):
    `gh pr diff --name-only` (pr_changed_files) lists only the new path, while BLOOM ci-tier.mjs lists both (git diff
    --no-renames), so a move out of scripts/ into docs/ is heavy there and must be heavy here too. [] when the PR renames
    nothing (and in a dry run); None when unknown (gh error, timeout, no head, or GitHub not at `head` after the read).
    A caller treats None as heavy. Cached per PR head."""
    if not url or DRY: return []
    if not head: return None
    c = _pr_renames_cache.get((url, head))
    if c is not None: return list(c)
    try: r = sh(["gh", "pr", "diff", url, "--color", "never"], timeout=120)
    except subprocess.TimeoutExpired: log(f"P4: gh pr diff timed out for {url}; renamed files unknown"); return None
    if r.returncode != 0: log(f"P4: gh pr diff failed for {url}: {((r.stderr or '') + (r.stdout or '')).strip()[:160]}; renamed files unknown"); return None
    old = [m.group(1) for m in PR_RENAME_FROM_RE.finditer(r.stdout or "")]
    if _pr_head(url) != head: log(f"P4: {url} is not at head {head[:12]} on GitHub after the diff read; renamed files unknown"); return None
    if len(_pr_renames_cache) > 256: _pr_renames_cache.clear()
    _pr_renames_cache[(url, head)] = old; return list(old)
def _pr_view(url):
    """pr_info as a dict; {} when GitHub's answer is unknown (gh error, timeout, or not an object)."""
    try: i = pr_info(url)
    except subprocess.TimeoutExpired: return {}
    return i if isinstance(i, dict) else {}
def _ref_of(info):
    """(head, base) commits of a pr_info answer; "" for each one GitHub did not report."""
    return str(info.get("headRefOid") or ""), str(info.get("baseRefOid") or "")
def _pr_ref(url):
    """queue-37: the PR's (head, base) commits as GitHub reports them, with "" for each one it does not report."""
    return _ref_of(_pr_view(url))
def _pr_head(url):
    """The PR's head commit as GitHub reports it, or "" when unknown."""
    return _pr_ref(url)[0]

# ---------- merge signals (labels + ready) for Charlie (owner 2026-12-08 10:35) ----------
# ready-to-merge (green): item status done (clean review) -> PR marked ready + label
# needs-attention (red): done-blocked / failed with a PR -> label + one short PR comment
# in-progress (grey): item has a PR and is still working (or queued again after an interruption)
MERGE_LABELS = {
    "ready-to-merge": ("0E8A16", "Charlie: merge this (clean review, or approved by an owner decision)"),
    "needs-owner-decision": ("B60205", "Charlie: answer the question in the queue comment. Do not merge yet"),
    "in-progress": ("FBCA04", "Agents are working on it. Nothing for Charlie to do"),
    "needs-attention": ("D93F0B", "Blocked or failed: T3 or an agent must fix it. Nothing for Charlie to do; do not merge"),
    "on-hold": ("6E7781", "Parked on purpose (waits on another PR, or kept for history). Do not merge"),
}
OWNER_NOTE_RE = re.compile(r"needs Charlie's decision|owner-decision=[1-9]")  # any open owner item, also after fix rounds (rev-bq-02 bq1-001)
def merge_signal_for(st, note=""):
    if st == "done": return "ready-to-merge"
    if st == "done-blocked" and OWNER_NOTE_RE.search(note or ""): return "needs-owner-decision"
    if st in ("done-blocked", "failed"): return "needs-attention"
    return "in-progress"
def pr_info(url):
    r = sh(["gh", "pr", "view", url, "--json", "state,isDraft,labels,headRefOid,baseRefOid,changedFiles"], timeout=60)   # queue-37: + base (L2) and file count (L1)
    if r.returncode != 0: return None
    try: return json.loads(r.stdout)
    except Exception: return None
GATE_FAILED_RE = re.compile(r"^\S+Z failed: (.+)$", re.M)
PROT_FAIL_RE = re.compile(r"protected regions check failed: (.*)")
# queue-17 (bq5-008, bq5-009): what check-all.mjs prints around a gate's output.
# A status line ends the block of a gate. Keep-going check-all (BLOOM ci-04) prints the next one right after it.
# Such a line is `ok   <gate> (<n>ms)` or `FAIL <gate> (<n>ms)`.
# Its summary line (`failed: a, b`) is no gate output. The same holds for its framing lines.
# GitHub may put the summary anywhere.
CHECKALL_GATE_LINE_RE = re.compile(r"^(?:ok {3}|FAIL )\S.* \(\d+ms\)$")
CHECKALL_SKIP_RE = re.compile("|".join([r"^failed: .+$", r"^all \d+ gates ok$", r"^last \d+ lines of .+:$", r"^failing tests in .+:$",
                                        r"^\(failing-test lines capped at .+\)$"]))
def _log_line(raw): return re.sub(r"^\S+Z ", "", raw).rstrip()
def gate_error_lines(text):
    """The protected-regions gate's error lines in a CI job log (one error per line, timestamps stripped)."""
    # queue-17 (rev-bq-05 bq5-008): a blank line no longer ends the block. An error printed after one was masked.
    # A status line or a `##[` line ends it.
    # check-all's summary line is skipped here. GATE_FAILED_RE reads its gate names, and an unknown name blocks there.
    out, on = [], False
    for raw in (text or "").splitlines():
        ln = _log_line(raw)
        m = PROT_FAIL_RE.search(ln)
        if m:   # the header carries the first error; it is always kept, whatever it looks like
            on = True
            if m.group(1).strip(): out.append(m.group(1).strip())
            continue
        if not on: continue
        if ln.startswith("##[") or CHECKALL_GATE_LINE_RE.match(ln): on = False; continue
        if ln.strip() and not CHECKALL_SKIP_RE.match(ln.strip()): out.append(ln.strip())
    return sorted(set(out))
def gate_section_lines(gate, text):
    """queue-17 (rev-bq-05 bq5-009): what check-all printed for a failed gate other than protected-regions.
    The block starts after its `FAIL <gate> (<n>ms)` line. A status line or a `##[` line ends it.
    Timestamps are stripped. Blank lines, check-all's framing lines and its summary line are skipped."""
    out, on = [], False
    start = re.compile(r"^FAIL " + re.escape(gate) + r" \(\d+ms\)$")
    for raw in (text or "").splitlines():
        ln = _log_line(raw)
        if start.match(ln): on = True; continue
        if not on: continue
        if ln.startswith("##[") or CHECKALL_GATE_LINE_RE.match(ln): on = False; continue
        if ln.strip() and not CHECKALL_SKIP_RE.match(ln.strip()): out.append(ln.strip())
    return sorted(set(out))
def red_lines_of(gate, text):
    """The red lines of one failed gate in a CI job log: gate_error_lines for protected-regions, gate_section_lines for any other."""
    return gate_error_lines(text) if gate == "protected-regions" else gate_section_lines(gate, text)
def unknown_red_lines(gate, text, lines=None):
    """Owner 9 Dec P12 / rev-bq-04 bq4-002: a PR whose protected-regions output shows a line the trunk does not is blocking.
    settings.known_trunk_red_lines = {gate: [exact trunk lines]}. No list, or no readable line, fails closed.
    queue-18 (bq4-008): `lines` are the gate's red lines as parsed before (ci_job_read); without them they are read from `text`."""
    # queue-17 (rev-bq-05 bq5-009): each known gate is compared now. Any gate but protected-regions used to be masked whole.
    # Its lines are what check-all printed for it (gate_section_lines). A gate with no list of its own blocks.
    lists = SETTINGS.get("known_trunk_red_lines")
    mine = lists.get(gate) if isinstance(lists, dict) else None
    known = {x for x in mine if isinstance(x, str)} if isinstance(mine, list) else set()
    lines = red_lines_of(gate, text) if lines is None else lines
    if not lines: return [f"{gate}: no error lines found in the log to compare with the trunk"]
    return [f"{gate}: new red line not on the trunk: {l[:160]}" for l in lines if l not in known]
# ---------- queue-18 (rev-bq-04 bq4-008): a failed job's log is downloaded and parsed once ----------
# Before queue-18 every label sync downloaded the log of every failed job again while the later gates of the head ran (up to
# 90 min, a resync every 10 min, up to 120 s per gh call). A finished job's log never changes (a re-run makes new job ids), so
# its parse is kept in state/<id>/ci-job-<run>-<job>: the gate names check-all named, and each named gate's red lines. The
# known-red lists and the waivers are applied after the read, so changing them never needs the log again.
CI_JOB_CACHE_V = 1
CI_JOB_CACHE_MAX = 256 * 1024   # characters of one parse; a bigger one is not kept (read again next time, never cut short)
CI_JOB_KEY_RE = re.compile(r"ci-job-\d{1,20}-\d{1,20}")
def ci_job_key(run_id, job_id): return f"ci-job-{run_id}-{job_id}"
def ci_job_parse(text):
    """{"v", "names", "lines"}: the gate names of check-all's `failed:` lines (in log order, as before) and each one's red lines."""
    names = [n.strip() for x in GATE_FAILED_RE.findall(text or "") for n in x.split(",") if n.strip()]
    return {"v": CI_JOB_CACHE_V, "names": names, "lines": {n: red_lines_of(n, text) for n in sorted(set(names))}}
def ci_job_parse_ok(d):
    """A kept parse is used only when its shape is exactly what ci_job_parse writes. Anything else is downloaded again."""
    if not isinstance(d, dict) or d.get("v") != CI_JOB_CACHE_V: return False
    names, lines = d.get("names"), d.get("lines")
    if not isinstance(names, list) or not isinstance(lines, dict) or not all(isinstance(n, str) for n in names): return False
    if set(lines) != set(names): return False
    return all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in lines.values())
def ci_job_read(id, slug, run_id, job_id):
    """The parse of one finished job's log (ci_job_parse), from state/<id>/ci-job-<run>-<job> or else downloaded once.
    None when the log cannot be read now (inconclusive, as before)."""
    key = ci_job_key(run_id, job_id)
    if CI_JOB_KEY_RE.fullmatch(key):
        try: d = json.loads(sget(id, key) or "null")
        except ValueError: d = None
        if ci_job_parse_ok(d): return d
    lg = sh(["gh", "api", "--allow-escape-sequences", f"repos/{slug}/actions/jobs/{job_id}/logs"], timeout=120)
    if lg.returncode != 0: return None
    d = ci_job_parse(lg.stdout)
    text = json.dumps(d, sort_keys=True)
    if CI_JOB_KEY_RE.fullmatch(key) and len(text) <= CI_JOB_CACHE_MAX: sset(id, key, text)
    return d
# ---------- queue-18 (rev-bq-04 bq4-001): a repo with no CI workflow ----------
CI_NONE = "none"   # repos.json "ci": "none"
CI_NO_CHECKS_RE = re.compile(r"\bno checks reported\b", re.I)
def repo_ci_none(repo):
    """True when repos.json sets "ci": "none" for `repo`: the repo has no CI workflow, so a PR head with no check at all is judged
    by its clean review alone. Only the exact string "none" counts. A repo the CI-load rules cover (settings ci_policy_repos,
    BLOOM by default) never does: its CI is required. Any other value, or a repo not in repos.json, reads CI as before."""
    r = REPOS.get(repo) if isinstance(repo, str) else None
    if not isinstance(r, dict) or r.get("ci") != CI_NONE: return False
    return not ci_policy_repo({"repo": repo})
def gh_no_checks(r):
    """`gh pr checks --json ...` found no check at all on the PR: exit 1 with "no checks reported" (gh 2.106, rev-bq-04), or
    exit 0 with an empty list. Any other answer (a gh error, bad JSON, checks) is not "no checks"."""
    if r.returncode == 1: return bool(CI_NO_CHECKS_RE.search((r.stderr or "") + "\n" + (r.stdout or "")))
    if r.returncode != 0: return False
    try: return json.loads(r.stdout or "null") == []
    except ValueError: return False
def check_run_id(c):
    m = re.search(r"/actions/runs/(\d+)", c.get("link") or ""); return m.group(1) if m else ""
def cancel_superseded(c, checks):
    """t265: a cancelled check that a NEWER run of the same workflow replaced on the same head: another check of the same name
    and workflow whose run id is higher (GitHub run ids grow with time) and whose result is pass or fail (a full-ci run replacing
    the light run its label cancelled, or the run of a push that superseded a pending one). Not a twin: an older run, a skipped or
    pending check, another workflow (rev-bq-pr17 B1: an older pass, or a light run's idle leg, must never hide a newer cancel or a
    job that hit its time limit). A cancel with no such twin, or with no run id to tell the runs apart, is still a cancel. A
    pending twin leaves the whole read inconclusive before this is asked (ci_unexpected_failures)."""
    rid = check_run_id(c)
    if c.get("bucket") != "cancel" or not rid: return False
    for o in checks:
        oid = check_run_id(o)
        if (o is not c and o.get("name") == c.get("name") and o.get("workflow") == c.get("workflow") and o.get("bucket") in ("pass", "fail")
                and oid and int(oid) > int(rid)): return True
    return False
def rerun_failed_once(id, rid, slug, head, name=""):
    """queue-30 task 3: `gh run rerun --failed` only for a run on the current PR head (its headSha read with `gh run view`, never
    gh api), at most once per run id (state/<id>/ci-rerun-<run id>), never for a superseded head. True when a re-run was started,
    False when the run is not re-run (already re-run once, or a superseded head), None when the run's head is unknown right now
    (inconclusive: the CI read waits and asks again at the next label sync)."""
    if sget(id, f"ci-rerun-{rid}"): return False
    v = sh(["gh", "run", "view", rid, "-R", slug, "--json", "headSha,status"], timeout=60)
    try: run_head = json.loads(v.stdout or "{}").get("headSha") or "" if v.returncode == 0 else ""
    except Exception: run_head = ""
    if not run_head: return None   # unknown head: not re-run now, not counted as red either
    if run_head != head:
        sset(id, f"ci-rerun-{rid}", f"not re-run: run is on {run_head[:8]}, the PR head is {head[:8]} (superseded head) {now_s()}")
        log(f"{id}: CI run {rid} failed on the superseded head {run_head[:8]} (PR head {head[:8]}); not re-run (queue-30)"); return False
    rr = sh(["gh", "run", "rerun", rid, "--failed", "-R", slug], timeout=60)
    sset(id, f"ci-rerun-{rid}", now_s())
    log(f"{id}: CI check '{name}' failed in run {rid} but passed in another run; re-ran the failed jobs once on head {head[:8]} ({'ok' if rr.returncode == 0 else 'rerun failed'})")
    return True
_verify = {}
NODE24 = "/usr/local/lib/bark-node24/bin/node"   # copy of CI's Node 24 tool (bark-recon CI runs Node 22 and 24); /srv is hidden in the sandbox
LATER_NODE_MISMATCH = 97   # queue-17: the exit code for a `node` of the wrong version (a host fault)
LATER_NODE_MISMATCH_RE = re.compile(r"^=== later gates: node \S* is not (\d+) ===$", re.M)
def later_gates_node_check(major, node_dir=""):
    """queue-17: a shell group that ends the whole run with LATER_NODE_MISMATCH, and a marker line, unless `node` (with node_dir
    first on PATH) is Node `major`. Both legs then run on the version they name, or nothing is recorded."""
    pre = f"PATH={node_dir}:$PATH " if node_dir else ""
    return ("{ v=$(" + pre + "node --version 2>/dev/null); case \"$v\" in v" + str(major) + ".*) ;; *) echo \"=== later gates: node "
            "${v:-missing} is not " + str(major) + " ===\"; exit " + str(LATER_NODE_MISMATCH) + ";; esac; }")
def later_gates_cmd(nxt, base, node24_dir):
    """rev-bq-05 / bq4-003 (b)(c): the later gates as CI would run them: the PR base as BARK_COMMIT_SCOPE_BASE and a pull_request
    event file (openapi.mjs compares the whole PR range), on Node 22 and then Node 24. Each leg prints a marker line first."""
    # queue-17: each leg first checks that `node` is the version it names (later_gates_node_check).
    # rev-bq-06 bq6-007: the gate name is shell-quoted. With json.dumps, a `$(...)` in a name ran.
    q = shlex.quote(nxt)
    return (f'ev="${{TMPDIR:-/tmp}}/bq-later-event.json"; printf \'{{"pull_request":{{"base":{{"sha":"%s"}}}}}}\' {base} > "$ev" && '
            f'export GITHUB_EVENT_PATH="$ev" BARK_COMMIT_SCOPE_BASE={base} CI=true && '
            f'(git cat-file -e {base}^{{commit}} 2>/dev/null || git fetch -q origin) && '
            f'{later_gates_node_check(22)} && node scripts/lockfile-check.mjs && npm ci --no-audit --no-fund && npm run build && '
            f'echo "=== later gates on node 22 ===" && node scripts/check-all.mjs --from {q} && '
            f'echo "=== later gates on node 24 ===" && {later_gates_node_check(24, node24_dir)} && '
            f'PATH={node24_dir}:$PATH node scripts/check-all.mjs --from {q}')
def later_gates_failures(o, rc, nxt):
    """Failures per Node leg from the later-gates output (marker lines split the legs)."""
    if rc == 0: return ""
    leg, out = "setup", []
    for ln in (o or "").splitlines():
        m = re.match(r"^=== later gates on node (\d+) ===$", ln.strip())
        if m: leg = f"node {m.group(1)}"; continue
        f = re.match(r"^failed: (.+)$", ln.strip())
        if f: out.append(f"local check-all --from {nxt} ({leg}): {f.group(1)}")
    return "|".join(out) or f"local check-all --from {nxt} ({leg}): setup or run failed rc={rc}"
def later_gates_from(order, stopped_at, jobs=None):
    """The gate the local later-gates run starts at: "" when no gate follows, None when the stop cannot be placed in `order`.
    check-all stops at its first red gate, so on a failed job every gate after its stop is unverified. One failed job, or jobs that
    all stopped at the same gates: after the last masked gate (bq3-001). queue-23: owner waivers can make failed jobs stop at
    different masked gates (`jobs`, one name list per job); then the run starts after the earliest job's stop, so no job's
    unverified gates are skipped, even if that re-runs a masked gate (a failure there blocks: fail closed)."""
    idx = [order.index(g) for g in stopped_at if g in order]
    if not idx: return None
    stop = max(idx)
    for j in jobs or []:
        ji = [order.index(g) for g in j if g in order]
        if not ji: return None
        stop = min(stop, max(ji))
    return order[stop + 1] if stop + 1 < len(order) else ""
def ensure_merge_labels():
    """Create or update the five status labels in every repo (owner 2026-12-08 22:18: every open PR carries one)."""
    for repo, r in REPOS.items():
        slug = r["slug"]
        for name, (color, desc) in list(MERGE_LABELS.items()) + list(CI_LABELS.items()):   # queue-30 t247: + full-ci
            c = sh(["gh", "label", "create", name, "-R", slug, "--color", color, "--description", desc, "--force"], timeout=60)
            if c.returncode != 0: log(f"label {name} on {slug}: create failed: {c.stderr.strip()[:150]}")
def unlabeled_prs():
    """Open PRs in any repo that carry none of the status labels (T3 labels these by hand)."""
    out = []
    for repo, r in REPOS.items():
        q = sh(["gh", "pr", "list", "-R", r["slug"], "--state", "open", "--limit", "200", "--json", "url,labels,title"], timeout=60)
        try: prs = json.loads(q.stdout or "[]")
        except Exception: prs = []
        for p in prs:
            if not ({l["name"] for l in p.get("labels", [])} & set(MERGE_LABELS)): out.append((p["url"], p.get("title", "")[:70]))
    return out

# ---------- CI load policy (queue-30; T3 t239, t240, t247, t248, 12 Dec 2026) ----------
# BLOOM has 2 self-hosted runners and each extra full CI run is 8 jobs of 40-70 minutes. For a PR in settings.ci_policy_repos
# (default BLOOM) the runner:
# - asks for full CI only from the label step, only when every review is clean on the exact PR head (reviewed-sha == head) and
#   no fix round is pending, and at most once per head (state/<id>/ci-full-sha);
# - picks the way to ask by origin/<trunk>'s .github/workflows/ci.yml (ci_mode): "plan-a" (it contains full-ci, t247): only a
#   money, protected-region or gate PR gets the label full-ci and needs 8/8; every other PR needs build (22) and gates (22) green
#   on the reviewed head. "trunk" (it contains the ready-to-merge trunk-mode rule, t240): the ready-to-merge label step is the
#   request. "two-tier" (it carries `bark-ci-tiers: v1`, queue-45, t296): plan A's rules, with the CI read of a two-tier run
#   (a `CI result` job): 7 required jobs for full-ci, CI result plus build (22) + gates (22) or a double-classified light run
#   otherwise (ci_full_run_state, ci_ordinary_run_state). "manual" (neither, or unreadable): state/<id>/ci-full-needed holds the head and one log line asks T3 to dispatch once;
# - never cancels a workflow run (`gh run cancel`) and dispatches nothing (`gh workflow run`): sh() refuses both (gh_refused). One
#   exception (queue-30e): ci_dispatch_full_once dispatches ci.yml once per head on a plan-A full-ci PR whose own ci.yml has no
#   "labeled" trigger but has workflow_dispatch (gh_dispatch_ok: exactly `gh workflow run ci.yml -R <slug> --ref <PR branch>`);
# - re-runs failed jobs only for a run on the current PR head, once per run (rerun_failed_once);
# - holds a push that only merges the trunk while a full run is in progress on the current head, unless the PR is DIRTY;
# - while MAIN-RED exists (hooks/main-watch.sh, t248) gives no PR ready-to-merge and asks for no full CI.
CI_LABELS = {"full-ci": ("5319E7", "full CI before merge: money, protected or gate change")}
CI_FULL_JOBS = ["build (22)", "build (24)", "unit (22)", "unit (24)", "system (22)", "system (24)", "gates (22)", "gates (24)"]
CI_LIGHT_JOBS = ["build (22)", "gates (22)"]
CI_FULL_PATHS = [".github/", "scripts/check-*", "docs/audit/protected-changes*"]   # gate and protected-changes files (plus settings.fable_paths)
CI_RUNNING = ("queued", "in_progress", "waiting", "pending", "requested")
# ---------- two-tier CI (queue-45, T3 t296, 13 Dec 2026; BLOOM ci-07-two-tier-workflow) ----------
# A run whose jobs include `CI result` is a two-tier run (per run, never per mode). Full-ci: these 7 must really run; unit (22)/(24)
# may skip their steps (their npm test is inside gates' npm run check) but a failed or cancelled unit job still fails the read.
# Ordinary: CI result plus build (22) + gates (22) (heavy), or plus light when the runner's own classifier also calls every file light.
CI_TIER_MARKER = "bark-ci-tiers: v1"   # in main's ci.yml: ci_mode "two-tier"
CI_TIER_RESULT = "CI result"
CI_TIER_LIGHT_JOB = "light"
CI_TIER_CHANGES_JOB = "changes"
CI_TIER_ONLY_JOBS = (CI_TIER_CHANGES_JOB, CI_TIER_LIGHT_JOB)   # two-tier jobs a legacy run never has: without CI result such a run is incomplete
CI_TIER_FULL_JOBS = ["build (22)", "build (24)", "system (22)", "system (24)", "gates (22)", "gates (24)", CI_TIER_RESULT]
CI_TIER_FULL_WORDS = "full (7 required, t296)"
CI_TIER_LIGHT_NOTE = "light CI run on a PR the runner classifies heavy: push again or add full-ci (t296)"
CI_JOB_NOT_FAILED = ("success", "skipped")   # any other conclusion of a finished job (failure, cancelled, timed_out, ...) is a failure
# ci_light_eligible: the default light allowlist (settings.ci_light_paths replaces it) and the exclusions that always apply. Kept in
# step with BLOOM scripts/ci-tier.mjs: the runner's list may only be stricter (a file the runner calls heavy is always safe).
CI_LIGHT_PATHS = ["*.md", "docs/**/*.md"]
CI_LIGHT_EXCLUDE = ["docs/audit/", "docs/review/", "docs/frontier/", ".github/", "scripts/", "packages/", "apps/", "programs/"]
# BLOOM ci-tier.mjs HEAVY_READ_DOCS mirrored: Markdown files ("x.md") and folders ("docs/x/") a heavy-only gate reads, never light.
# Copied from ci-07's draft ci-tier.mjs on 13 Dec 2026 (the sorted union of HEAVY_GATE_DOCS). Extra entries only make the
# runner stricter, so a later BLOOM removal stays safe; a BLOOM addition needs the same entry here first.
CI_LIGHT_HEAVY_READ_DOCS = [
    "docs/api-changelog.md", "docs/api-launchpad.md", "docs/bark/recon-import/combined-gate-scope.md", "docs/embed-widget.md",
    "docs/env.md", "docs/eval/", "docs/evidence/", "docs/fixtures/", "docs/frontier-todos.md", "docs/gates.md", "docs/lifecycle.md",
    "docs/oracles/", "docs/package-index.md", "docs/recon/", "docs/research/bark-map.md", "docs/routes.md",
    "docs/runbooks/alerts.md", "docs/serve.md", "docs/state-of-the-project.md",
]
CI_LIGHT_PLAIN_RE = re.compile(r"[A-Za-z0-9._/-]+\Z")   # BLOOM ci-tier.mjs: plain paths only (git quotes or escapes anything unusual)
def _ci_glob_re(g):
    """A path glob as a regex: `**/` any number of folders (also none), `*` and `?` never cross a `/`."""
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i): out += "(?:[^/]+/)*"; i += 3
        elif g.startswith("**", i): out += ".*"; i += 2
        elif g[i] == "*": out += "[^/]*"; i += 1
        elif g[i] == "?": out += "[^/]"; i += 1
        else: out += re.escape(g[i]); i += 1
    return re.compile(out + r"\Z")
def _ci_path_in(f, p):
    """f is in path p the way file_in_area reads an area (bqlib/overlap.py sits above this module): a glob matches with fnmatch
    (its * crosses folders: wider, so stricter here) or, ending in /, as a folder prefix; a plain path is the file or a folder."""
    if any(c in p for c in "*?["):
        import fnmatch
        return fnmatch.fnmatchcase(f, p) or (p.endswith("/") and f.startswith(re.split(r"[*?\[]", p, 1)[0].rstrip("/") + "/"))
    p = p.rstrip("/"); return bool(p) and (f == p or f.startswith(p + "/"))
def ci_light_eligible(path):
    """queue-45 (t296): may a changed file ride a light CI run? Only a Markdown file (*.md) under docs/ or at the repository root
    (settings.ci_light_paths, a list of globs, replaces that allowlist), never under docs/audit/, docs/review/, docs/frontier/,
    .github/, scripts/, packages/, apps/ or programs/, never a protected-changes file, never a path of CI_FULL_PATHS,
    settings.full_ci_paths or settings.fable_paths, never a file or folder of CI_LIGHT_HEAVY_READ_DOCS (BLOOM HEAVY_READ_DOCS).
    Like BLOOM's lightEligible, only a plain path of A-Z a-z 0-9 . _ / - up to 4096 characters can be light (a space or a
    non-ASCII letter is heavy); an odd path (absolute, . or .., backslash, empty part) is never light. Fails closed."""
    f = str(path or "")
    if not f or len(f) > 4096 or not CI_LIGHT_PLAIN_RE.match(f) or f.startswith("/") or any(x in ("", ".", "..") for x in f.split("/")): return False
    allow = SETTINGS.get("ci_light_paths")
    allow = [str(g) for g in allow] if isinstance(allow, list) else CI_LIGHT_PATHS
    if not any(_ci_glob_re(g).match(f) for g in allow): return False
    low = f.lower()
    if "protected-changes" in low: return False
    if any(f.startswith(e) if e.endswith("/") else f == e for e in CI_LIGHT_HEAVY_READ_DOCS): return False
    deny = CI_LIGHT_EXCLUDE + CI_FULL_PATHS + [str(p) for p in list(SETTINGS.get("full_ci_paths") or []) + list(SETTINGS.get("fable_paths") or [])]
    return not any(_ci_path_in(f, p) or _ci_path_in(low, p.lower()) for p in deny)
MAIN_RED_FILE = P("MAIN-RED")
MAIN_RED_NOTE = "main is red (MAIN-RED): no ready-to-merge until main is green again; the label comes back by itself (t248)"
def item_row(id): return next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
def ci_policy_repo(it): return bool(it) and it.get("repo") in (SETTINGS.get("ci_policy_repos") or ["BLOOM"])
_CI_YML = {}
_CI_MODE_LAST = {}
def ci_main_yml(repo):
    """origin/<trunk>:.github/workflows/ci.yml in the runner's checkout of `repo` (read-only git show), or None when unreadable.
    Read at most every settings.ci_yml_refresh_s (600) seconds. The fetch is best effort: when it fails or times out, git show
    of the local ref (the last fetched main) still runs (fix1). A failed read is not cached, so the next call tries again."""
    c = _CI_YML.get(repo)
    if c and time.time() - c[0] < SETTINGS.get("ci_yml_refresh_s", 600): return c[1]
    r = REPOS.get(repo) or {}; path, trunk = r.get("path"), r.get("trunk") or "main"; text = None
    if path and os.path.isdir(path):
        try: sh(["git", "-C", path, "fetch", "-q", "origin", trunk], timeout=120)
        except subprocess.TimeoutExpired: log(f"ci.yml of {repo}: git fetch timed out; reading the local origin/{trunk} (queue-30)")
        try:
            s = sh(["git", "-C", path, "show", f"origin/{trunk}:.github/workflows/ci.yml"], timeout=60)
            if s.returncode == 0: text = s.stdout
        except subprocess.TimeoutExpired: text = None
    if text is not None: _CI_YML[repo] = (time.time(), text)
    return text
CI_MODES = ("two-tier", "plan-a", "trunk", "manual")
CI_LABEL_MODES = ("plan-a", "two-tier")   # the full-ci label is the request (t247); two-tier keeps every plan-a rule (t296)
def _ci_mode_file(repo): return P("state", f"ci-mode-{re.sub(r'[^A-Za-z0-9_.-]', '_', str(repo))}")
def ci_mode(repo):
    """two-tier (queue-45, t296: ci.yml carries the marker line `bark-ci-tiers: v1`; every plan-a rule holds, only the CI read
    changes), plan-a (t247 patch on main: ci.yml names full-ci), trunk (t240 patch: ci.yml names ready-to-merge), else manual.
    fix1: a failed read never downgrades the mode. The last mode read from a readable ci.yml is kept (in memory and in
    state/ci-mode-<repo>, so a runner restart keeps it); "unknown" only when no read ever worked. ci_policy_gate holds a PR
    the runner already requested at "unknown" (in-progress), so a light run can never stand in for the full run."""
    t = ci_main_yml(repo)
    if t is None:
        last = _CI_MODE_LAST.get(repo)
        if not last:
            try: last = open(_ci_mode_file(repo)).read().strip()
            except OSError: last = ""
            if last in CI_MODES: _CI_MODE_LAST[repo] = last
            else: last = ""
        return last or "unknown"
    mode = "two-tier" if CI_TIER_MARKER in t else "plan-a" if "full-ci" in t else "trunk" if "ready-to-merge" in t else "manual"
    if _CI_MODE_LAST.get(repo) != mode:
        _CI_MODE_LAST[repo] = mode
        try:
            with open(_ci_mode_file(repo), "w") as f: f.write(mode + "\n")
        except OSError as e: log(f"ci mode of {repo}: cannot write {relhome(_ci_mode_file(repo))}: {e}")
    return mode
def ci_jobs_state(url, names):
    """The named jobs of the CI workflow (settings.ci_workflow_name, default CI) on the PR head, from gh pr checks: "pass" when
    each has a passing check, "pending" while one is queued or running or has not reported, a list of the names that failed or
    were cancelled, or None on a gh error. Only for the light jobs (build (22), gates (22)), which really run in a light run:
    gh pr checks cannot tell a light run's step-skipped "success" from a real one, so 8/8 is read with ci_full_run_state.
    queue-45: called by ci_ordinary_run_state only for a run without `CI result` (legacy layout); a two-tier run is read from
    its jobs, since its build (22) and gates (22) skip their steps on a light PR."""
    r = sh(["gh", "pr", "checks", url, "--json", "name,bucket,state,link,workflow"], timeout=60)
    if r.returncode not in (0, 8): return None
    try: checks = json.loads(r.stdout or "[]")
    except Exception: return None
    wf = SETTINGS.get("ci_workflow_name", "CI"); bad, pending = [], False
    for n in names:
        cs = [c for c in checks if c.get("name") == n and c.get("workflow") in (None, "", wf)]
        b = {c.get("bucket") for c in cs if not cancel_superseded(c, cs)}   # t265: a cancel replaced by a newer run of the same job is not a failure
        if "pending" in b: pending = True
        elif b & {"fail", "cancel"}: bad.append(n)
        elif "pass" not in b: pending = True
    return bad or ("pending" if pending else "pass")
CI_SETUP_STEPS = ("Set up job", "Complete job")
CI_REQUEST_SLACK_S = 60   # clock skew allowance: the light run of the head was created long before (it had finished)
def ci_request_time():
    """The time recorded with a full-CI request (state/<id>/ci-full-at, UTC), a little before the gh call that makes it."""
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=CI_REQUEST_SLACK_S)).strftime("%Y-%m-%dT%H:%M:%SZ")
def _ci_ts(s):
    try: return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception: return None
def ci_full_tag(id, head):
    """t252 M1: the part of the CI cache key that ties a cached answer to the full-CI request of this head ("" before any request,
    and in manual mode). An answer cached from the light run before the request is never read after it."""
    at = sget(id, "ci-full-at") if sget(id, "ci-full-sha") == head else None
    return "" if at is None else "-full-" + (re.sub(r"\D", "", at)[:14] or "any")
def ci_job_really_ran(j):
    """A light run's six idle legs skip every step and still report success under the real job names (BLOOM docs/ci.md; t252
    M1). A job counts as run only when one of its own steps (not GitHub's "Set up job", "Complete job" or a "Post ..." step)
    succeeded. Fails closed: a job with no step list does not count."""
    return any(s.get("conclusion") == "success" and s.get("name") not in CI_SETUP_STEPS and not str(s.get("name", "")).startswith("Post ")
               for s in j.get("steps") or [])
CI_STEP_IDLE = ("skipped", "", None)
def ci_run_ran_nothing(jobs):
    """queue-43: a run in which no step of any job ran: every job has no step list, or only steps that were skipped or never
    got a conclusion. GitHub's own "Set up job" counts as a step that ran (the job had a runner). Fails safe: a run with no
    jobs at all is not called empty here (it is a queued run or a label-only run, handled by the caller)."""
    return bool(jobs) and not any(s.get("conclusion") not in CI_STEP_IDLE for j in jobs for s in (j.get("steps") or []))
CI_CANCEL_ONLY = ("success", "cancelled", "skipped", "", None)
def ci_run_cancel_only(jobs):
    """queue-44b: a cancelled run in which no job failed: every job is success, cancelled, skipped or has no conclusion yet.
    Fails closed: failure, timed_out and any other conclusion (startup_failure, action_required, ...) count as failed."""
    return all(j.get("conclusion") in CI_CANCEL_ONLY for j in jobs)
def ci_run_two_tier(jobs):
    """queue-45 (t296): a two-tier run is one whose jobs include a job named exactly `CI result`. Per run, never per mode, so the
    BLOOM PR that brings the two-tier workflow is read right before main has it. Any other run is read exactly as before."""
    return any(j.get("name") == CI_TIER_RESULT for j in jobs or [])
def ci_full_names(jobs, names=None):
    """The jobs a full read needs from this run: `names` when the caller gives them, else CI_TIER_FULL_JOBS (7) for a two-tier
    run (ci_run_two_tier) and CI_FULL_JOBS (8) for any other run."""
    return list(names) if names else list(CI_TIER_FULL_JOBS if ci_run_two_tier(jobs) else CI_FULL_JOBS)
def _ci_last(jobs, n):
    """The last job of name n in the run (a re-run job is listed again), or None."""
    js = [j for j in jobs or [] if j.get("name") == n]
    return js[-1] if js else None
def _ci_job_ok(j):
    """The job finished, succeeded and really ran (ci_job_really_ran)."""
    return bool(j) and j.get("status") == "completed" and j.get("conclusion") == "success" and ci_job_really_ran(j)
def ci_tier_failed_jobs(jobs, skip=()):
    """queue-45: the finished jobs of a two-tier run, other than `skip`, whose conclusion is a failure (not CI_JOB_NOT_FAILED:
    failure, cancelled, timed_out, startup_failure, ...), read on the last job of each name. A unit job is not required by the
    full rule, but a failed or cancelled one still fails the read (t296)."""
    out = []
    for n in dict.fromkeys(j.get("name") for j in jobs or []):
        if n in skip: continue
        j = _ci_last(jobs, n)
        if j.get("status") == "completed" and j.get("conclusion") not in CI_JOB_NOT_FAILED: out.append(n)
    return out
def ci_run_full_pass(jobs, names=None):
    """queue-44b: every one of `names` (default ci_full_names: the 8, or the 7 of a two-tier run) is in the run, completed,
    successful and really ran (ci_job_really_ran), read as ci_full_run_state reads a job (the last job of that name).
    queue-45: in a two-tier run no other job (a unit job) failed or was cancelled either; a run with a changes or light job but
    no CI result (ci_run_tier_incomplete) is never a pass under the default names."""
    if not names and ci_run_tier_incomplete(jobs): return False
    names = ci_full_names(jobs, names)
    if not all(_ci_job_ok(_ci_last(jobs, n)) for n in names): return False
    return not (ci_run_two_tier(jobs) and ci_tier_failed_jobs(jobs, names))
_CI_READ_LAYOUT = {}   # (id, head) -> "two-tier" or "legacy": the layout of the run the last CI read of that head read
def _ci_layout_seen(id, head, jobs):
    if len(_CI_READ_LAYOUT) > 512: _CI_READ_LAYOUT.clear()
    _CI_READ_LAYOUT[(id, head)] = "two-tier" if ci_run_two_tier(jobs) else "legacy"
def ci_read_layout(id, head):
    """queue-45: "two-tier", "legacy", or None when no CI read of this head has read a run yet (in this process)."""
    return _CI_READ_LAYOUT.get((id, head))
def ci_full_words(id, head, mode=None):
    """How notes and log lines name the full rule: CI_TIER_FULL_WORDS ("full (7 required, t296)") when the run last read at this
    head was a two-tier run, or no run was read yet and the mode is two-tier; else "8/8" as before."""
    lay = ci_read_layout(id, head)
    return CI_TIER_FULL_WORDS if lay == "two-tier" or (lay is None and mode == "two-tier") else "8/8"
def _ci_head_runs(url, head, since):
    """The CI runs (settings.ci_workflow_name) on `head`, newest first (gh run list --commit), created at or after `since` (None:
    every run on the head), runs that GitHub skipped (label-only) left out; and run_jobs(run): its jobs (gh run view --json jobs,
    read once per run per call), None on a gh error. None when the URL is no github.com PR, there is no head, or on a gh error."""
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url or "")
    if not m or not head: return None
    slug, wf = m.group(1), SETTINGS.get("ci_workflow_name", "CI")
    r = sh(["gh", "run", "list", "-R", slug, "--commit", head, "--limit", "50", "--json", "databaseId,createdAt,status,conclusion,workflowName,headSha,event"], timeout=60)
    if r.returncode != 0: return None
    try: runs = json.loads(r.stdout or "[]")
    except Exception: return None
    runs = [x for x in runs if x.get("workflowName") == wf and x.get("headSha", head) == head and x.get("conclusion") != "skipped"
            and (since is None or (_ci_ts(x.get("createdAt")) or 0) >= since)]
    runs.sort(key=lambda x: _ci_ts(x.get("createdAt")) or 0, reverse=True)
    seen = {}
    def run_jobs(x):
        """The jobs of run x (gh run view, read once per call of the CI read), or None on a gh error."""
        rid = str(x.get("databaseId"))
        if rid not in seen:
            v = sh(["gh", "run", "view", rid, "-R", slug, "--json", "jobs,status,conclusion"], timeout=60)
            if v.returncode != 0: return None
            try: seen[rid] = json.loads(v.stdout or "{}").get("jobs") or []
            except Exception: return None
        return seen[rid]
    return runs, run_jobs
def ci_run_has_jobs(jobs, names):
    """Whether a run is more than a label-only run or a queued run with no jobs yet: a legacy run has a job of one of `names`
    (a label-only run has bare names: build, unit, ...); queue-45: a two-tier run needs such a job that GitHub did not skip
    at job level (its label-only run lists light and CI result under their own names, all skipped)."""
    if not ci_run_two_tier(jobs): return any(j.get("name") in names for j in jobs)
    return any(j.get("name") in names and j.get("conclusion") != "skipped" for j in jobs)
def _ci_pick_run(runs, run_jobs, names_of, passed):
    """The run a CI read reads, among the 6 newest of `runs` (newest first): (run, jobs); (None, None) when there is none; None on
    a gh error. names_of(jobs): the job names that make a run more than a label-only run or a queued run with no jobs yet;
    passed(jobs): the earlier pass of queue-44b. Both follow the run's own layout (queue-45: legacy 8 jobs, or two-tier).
    t265 L1: a cancelled run that is not the newest is not read.
    queue-43 (T3 t285): a cancelled run that ran no step (ci_run_ran_nothing) is skipped when another run on the head that was
    not cancelled has the same createdAt: GitHub can start two runs in the same second and cancel one before it begins, and
    the list order then decides nothing. A newer run is still the one read (its real failure or real cancel counts), and a
    tie of empty cancelled runs only is read as before.
    queue-44b (T3 t285): a cancelled run with no failed job (ci_run_cancel_only) is skipped when a run on the head with a
    strictly earlier createdAt, inside the same filter and among the runs this read can reach, passed (`passed`): cancelling
    a redundant run on a head that already has a passing run then leaves the PR as it was. The runs after it are read as
    usual, so a real failure or a run still going between the two is the one read. A cancelled run with a failed or
    timed-out job, or with no earlier pass, is read as before; a same-second tie is not earlier (queue-43 decides it). A
    cancelled run with a failed or timed-out job further down (t265 L1 would skip it, so it is never read) ends the search
    before any pass: the newer cancelled run is then read as before."""
    reach = runs[:6]
    for k, x in enumerate(reach):
        if k and x.get("conclusion") == "cancelled": continue   # t265 L1: the light run a later run replaced (full-ci label at creation) is not the run to read
        jobs = run_jobs(x)
        if jobs is None: return None
        if not ci_run_has_jobs(jobs, names_of(jobs)): continue   # a label-only run, or a queued run with no jobs yet
        if x.get("conclusion") == "cancelled" and ci_run_ran_nothing(jobs):
            t = _ci_ts(x.get("createdAt")) or 0
            if any(o is not x and (_ci_ts(o.get("createdAt")) or 0) == t and o.get("conclusion") != "cancelled" for o in runs):
                continue   # queue-43: the empty cancelled twin of a run created in the same second is not the run to read
        t = _ci_ts(x.get("createdAt"))
        if x.get("conclusion") == "cancelled" and t is not None and ci_run_cancel_only(jobs):
            earlier = False
            for o in reach[k + 1:]:
                to = _ci_ts(o.get("createdAt"))
                if o.get("conclusion") == "cancelled":
                    oj = run_jobs(o)
                    if oj is None: return None
                    if not ci_run_cancel_only(oj): break   # a cancelled run with a failed job (t265 L1 would hide it) ends the search: no skip
                if to is None or to >= t: continue   # queue-44b: strictly earlier only; a same-second tie is queue-43's
                oj = run_jobs(o)
                if oj is None: return None
                if passed(oj): earlier = True; break
            if earlier: continue   # queue-44b: a redundant run cancelled on a head that already passed is not the run to read
        return x, jobs
    return None, None
def ci_full_run_state(id, url, head, names=None):
    """t252 M1: the named jobs of the full CI run the runner requested at `head`, read from the run itself (gh run list --commit,
    then gh run view --json jobs), never from gh pr checks (one check per name, and a light run's idle legs report success under
    the same names) and never from the light-run answer cached before the request. The names: `names` when given, else per run
    (queue-45, t296, ci_full_names): the 8 of CI_FULL_JOBS, or for a two-tier run (a `CI result` job, ci_run_two_tier) the 7 of
    CI_TIER_FULL_JOBS; unit (22)/(24) of a two-tier run may skip their steps, but a failed or cancelled job of that run that is
    not one of the 7 (ci_tier_failed_jobs) is still a failure, and one still going keeps the read pending.
    The run: the newest CI run on `head` created at or after state/<id>/ci-full-at (the request time; "any" = every run on the
    head, used when the head was out of draft already and so ran full) whose jobs carry the names; label-only runs (bare job
    names, all skipped) do not count; the queue-43 empty twin and the queue-44b redundant cancelled run are passed over
    (_ci_pick_run, on the run's own layout). "pass" when each job succeeded and really ran (ci_job_really_ran); "pending"
    while there is no such run yet (the window right after the request), it or a job is still going, or a job is only a
    light run's idle leg; a list of the names that failed, were cancelled or skipped, or are missing from the finished run;
    None on a gh error."""
    if not re.match(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+", url or "") or not head: return None
    at = sget(id, "ci-full-at") or ""; since = None if at in ("", "any") else _ci_ts(at)
    if at not in ("", "any") and since is None: return None
    got = _ci_head_runs(url, head, since)
    if got is None: return None
    runs, run_jobs = got
    pick = _ci_pick_run(runs, run_jobs, lambda js: [n for n in ci_full_names(js, names) if n != CI_TIER_RESULT],
                        lambda js: ci_run_full_pass(js, names))
    if pick is None: return None
    x, jobs = pick
    if x is None: return "pending"
    _ci_layout_seen(id, head, jobs)
    need, tier = ci_full_names(jobs, names), ci_run_two_tier(jobs)
    done = (x.get("status") or "") not in CI_RUNNING
    if not names and ci_run_tier_incomplete(jobs):   # queue-45 review: a two-tier run whose CI result is not listed yet (or missing)
        return [f"{CI_TIER_RESULT} (not in run {x.get('databaseId')})"] if done else "pending"
    bad, pending = [], False
    for n in need:
        j = _ci_last(jobs, n)
        if j is None:
            if done: bad.append(f"{n} (not in run {x.get('databaseId')})")
            else: pending = True
            continue
        if j.get("status") != "completed": pending = True
        elif j.get("conclusion") == "success":
            if not ci_job_really_ran(j): pending = True   # a light run's idle leg: the full run is still to come
        else: bad.append(n)
    if tier:   # queue-45: the jobs the 7 do not need (unit, changes, light) must not fail; one still going keeps it pending
        bad += ci_tier_failed_jobs(jobs, need)
        if any(j.get("name") not in need and j.get("status") != "completed" for j in jobs): pending = True
    return bad or ("pending" if pending else "pass")
def _ci_tier_ordinary(jobs):
    """queue-45 (t296): a two-tier run read for an ordinary PR, from its jobs: the names of finished jobs that failed or were
    cancelled (a skipped CI result too); "pending" while CI result, build (22), gates (22) or light is still going; "heavy"
    when CI result, build (22) and gates (22) succeeded and really ran; "light" when CI result and light did; else
    ("attention", note)."""
    bad = ci_tier_failed_jobs(jobs)
    r = _ci_last(jobs, CI_TIER_RESULT)
    if r is None: return ("attention", f"no {CI_TIER_RESULT} job in the run (t296)")
    if r.get("status") == "completed" and r.get("conclusion") == "skipped": bad.append(f"{CI_TIER_RESULT} (skipped)")
    if bad: return bad
    if any(j is not None and j.get("status") != "completed" for j in (_ci_last(jobs, n) for n in [CI_TIER_RESULT] + CI_LIGHT_JOBS + [CI_TIER_LIGHT_JOB])):
        return "pending"
    if not _ci_job_ok(r): return ("attention", f"{CI_TIER_RESULT} reported success without running a step: not accepted (t296)")
    if all(_ci_job_ok(_ci_last(jobs, n)) for n in CI_LIGHT_JOBS): return "heavy"
    if _ci_job_ok(_ci_last(jobs, CI_TIER_LIGHT_JOB)): return "light"
    return ("attention", f"{CI_TIER_RESULT} passed, but neither build (22) + gates (22) nor light really ran: not accepted (t296)")
def ci_run_tier_incomplete(jobs):
    """queue-45 review: a run without `CI result` that has a `changes` or `light` job (CI_TIER_ONLY_JOBS) is a two-tier run whose
    CI result is not listed yet, or missing. A legacy run never has those jobs. Never green (t296: pass only when CI result
    succeeded and really ran)."""
    return not ci_run_two_tier(jobs) and any(j.get("name") in CI_TIER_ONLY_JOBS for j in jobs or [])
def _ci_ordinary_pass(jobs):
    """queue-44b's earlier pass for the ordinary read: a two-tier run read heavy or light; a legacy run with build (22) and
    gates (22) succeeded and really ran (a run with a changes or light job but no CI result never: ci_run_tier_incomplete)."""
    if ci_run_two_tier(jobs): return _ci_tier_ordinary(jobs) in ("heavy", "light")
    if ci_run_tier_incomplete(jobs): return False
    return all(_ci_job_ok(_ci_last(jobs, n)) for n in CI_LIGHT_JOBS)
def ci_ordinary_run_state(id, url, head):
    """queue-45 (t296): the CI read of an ordinary (not full-ci) PR in plan-a or two-tier mode. The run: the newest CI run on
    `head` that is more than a label-only run, picked as the full read picks (_ci_pick_run: t265 L1, queue-43, queue-44b), read
    from its jobs (gh run list, gh run view), never from gh pr checks alone:
    - no such run yet: "pending" (fail closed);
    - a run without `CI result` but with a `changes` or `light` job (ci_run_tier_incomplete: a two-tier run whose CI result is
      not listed yet, or missing): "pending" while the run is going, else ("attention", note); never gh pr checks;
    - a run without `CI result` (legacy layout): the earlier read exactly, ci_jobs_state(build (22), gates (22)) from gh pr
      checks; only a build (22) or gates (22) of that run that reported success without running a step is never accepted
      (a two-tier run whose CI result is not listed yet, or missing; a legacy run never has one): "pending" while the run is
      going, else ("attention", note);
    - a two-tier run (_ci_tier_ordinary): the failed or cancelled names; "pending"; "pass" when heavy; when light, "pass" only
      if the runner's own classifier agrees: every file of pr_changed_files at `head`, and the old path of every renamed file
      (pr_renamed_from), is ci_light_eligible; an unknown or empty list, or any file that is not, is ("attention", CI_TIER_LIGHT_NOTE).
    Returns "pass", "pending", a list of failed job names, ("attention", note), or None on a gh error."""
    got = _ci_head_runs(url, head, None)
    if got is None: return None
    runs, run_jobs = got
    def names_of(js):
        return [n for n in ci_full_names(js) if n != CI_TIER_RESULT] + ([CI_TIER_LIGHT_JOB] if ci_run_two_tier(js) else [])
    pick = _ci_pick_run(runs, run_jobs, names_of, _ci_ordinary_pass)
    if pick is None: return None
    x, jobs = pick
    if x is None: return "pending"   # no CI run on this head yet: never green without one
    _ci_layout_seen(id, head, jobs)
    done = (x.get("status") or "") not in CI_RUNNING
    if ci_run_tier_incomplete(jobs):   # queue-45 review: a heavy two-tier run must not pass through gh pr checks before CI result runs
        if not done: return "pending"
        return ("attention", f"CI run {x.get('databaseId')} on {head[:8]} has a {' and '.join(n for n in CI_TIER_ONLY_JOBS if _ci_last(jobs, n))} "
                             f"job but no {CI_TIER_RESULT} job: not accepted as green (t296)")
    if not ci_run_two_tier(jobs):
        idle = [n for n in CI_LIGHT_JOBS if (_ci_last(jobs, n) or {}).get("status") == "completed"
                and _ci_last(jobs, n).get("conclusion") == "success" and not ci_job_really_ran(_ci_last(jobs, n))]
        if idle:
            if not done: return "pending"
            return ("attention", f"CI run {x.get('databaseId')} on {head[:8]} has no {CI_TIER_RESULT} job and its {' and '.join(idle)} "
                                 f"skipped every step: not accepted as green (t296)")
        return ci_jobs_state(url, CI_LIGHT_JOBS)
    st = _ci_tier_ordinary(jobs)
    if st == "heavy": return "pass"
    if st != "light": return st
    files = pr_changed_files(id, head)
    old = pr_renamed_from(url, head) if files else None   # queue-45 review: a renamed file's old path is changed too (BLOOM --no-renames)
    heavy = [f for f in (files or []) + (old or []) if not ci_light_eligible(f)]
    if files and old is not None and not heavy: return "pass"
    why = "the changed files are unknown" if files is None else "the renamed files are unknown" if files and old is None else "no changed file is listed" if not files else f"{len(heavy)} file(s) are not light-eligible, e.g. {heavy[0][:80]}"
    gh_note(f"tier-light-{id}-{head[:12]}", f"{id}: light CI run {x.get('databaseId')} on {head[:8]} not accepted: {why} (queue-45, t296)", every=3600)
    return ("attention", CI_TIER_LIGHT_NOTE)
_YML_PLAIN_Q = re.compile(r"""['"][\w.-]*['"]""")
def _yml_clean(t):
    """The ci.yml text with CR removed, every quoted string that is not a plain word blanked to "" (a quoted value can then never
    look like a key, review L3), and comments stripped."""
    out = []
    for ln in (t or "").replace("\r", "").split("\n"):
        ln = re.sub(r"""'[^'\n]*'|"[^"\n]*\"""", lambda q: q.group(0) if _YML_PLAIN_Q.fullmatch(q.group(0)) else '""', ln)
        out.append(re.sub(r"(^|\s)#.*$", "", ln))
    return "\n".join(out) + "\n"
def _yml_on_block(t):
    """The top-level on: (also 'on': / "on":) block of a cleaned ci.yml: the rest of its line and the indented lines under it,
    or None. Keys elsewhere in the file (a pull_request: under jobs, review L3) are outside it."""
    m = re.search(r"""^(?:on|'on'|"on")[ ]*:([^\n]*)\n((?:[ ]+[^\n]*\n|[ ]*\n)*)""", t, re.M)
    return (m.group(1), m.group(2)) if m else None
_YML_WORD = r"""['"]?[\w-]+['"]?"""
def ci_yml_runs_on_label(t):
    """t266: whether a ci.yml starts a run when a label is added to a pull request: its pull_request trigger has a types list with
    "labeled" (plan A, #144). A PR branch cut before #144 carries the old ci.yml (pull_request, no types): the label starts nothing.
    Comments are stripped; the block is the lines indented deeper than the pull_request key, inside the top-level on: block.
    queue-30e (review L3): quoted items and keys, blank lines between list items, a scalar `types: labeled` and the inline
    `on: {pull_request: {types: [...]}}` count; a `types:` text inside a quoted value never does."""
    on = _yml_on_block(_yml_clean(t))
    if not on: return False
    segs = []
    im = re.search(r"""(?:^|[{,])[ ]*['"]?pull_request['"]?[ ]*:[ ]*(\{[^{}]*\})""", on[0])
    if im: segs.append(im.group(1))
    for m in re.finditer(r"""^([ ]+)['"]?pull_request['"]?[ ]*:([^\n]*)\n((?:\1[ ]+[^\n]*\n|[ ]*\n)*)""", on[1], re.M):
        segs.append(m.group(2) + "\n" + m.group(3))
    for seg in segs:
        for tm in re.finditer(r"""(?:^|[{,])[ ]*['"]?types['"]?[ ]*:[ ]*(\[[^\]]*\]|(?:\n(?:[ ]*\n)*[ ]*-[ ]*""" + _YML_WORD + r"""[ ]*)+|""" + _YML_WORD + ")",
                              seg, re.M):
            if re.search(r"(?<![\w-])labeled(?![\w-])", tm.group(1)): return True
    return False
def ci_yml_has_dispatch(t):
    """queue-30e (review L5): whether a ci.yml can be dispatched: workflow_dispatch in its top-level on: block (a key, or an item
    of `on: [push, workflow_dispatch]`, or `on: workflow_dispatch`). A wrong True only costs a failed dispatch: GitHub refuses it
    and the note asks T3, as for any failed dispatch."""
    on = _yml_on_block(_yml_clean(t))
    return bool(on) and bool(re.search(r"""(?<![\w-])['"]?workflow_dispatch['"]?(?![\w-])""", on[0] + "\n" + on[1]))
_HEAD_YML = {}
def ci_head_yml(repo, url, head):
    """queue-30e: (text, "") of .github/workflows/ci.yml AT the PR head, or (None, why) when it cannot be read. Read-only git in
    the runner's checkout: the fetch writes objects only (no FETCH_HEAD, no ref), so it cannot race ci_main_yml's fetch. A
    commit's file never changes, so a read is kept in memory per (repo, head); a failed read is not, the next call tries again."""
    if (repo, head) in _HEAD_YML: return _HEAD_YML[(repo, head)], ""
    m = re.match(r"https://github\.com/[^/\s]+/[^/\s]+/pull/(\d+)", url or ""); path = (REPOS.get(repo) or {}).get("path")
    if not m or not head or not path or not os.path.isdir(path): return None, "no repo path or URL"
    why = ""
    try:
        f = sh(["git", "-C", path, "fetch", "-q", "--no-write-fetch-head", "origin", f"pull/{m.group(1)}/head"], timeout=120)
        if f.returncode != 0: why = "fetch failed"
        elif sh(["git", "-C", path, "cat-file", "-e", f"{head}^{{commit}}"], timeout=30).returncode != 0: why = "head not fetched"
        else:
            y = sh(["git", "-C", path, "show", f"{head}:.github/workflows/ci.yml"], timeout=60)
            if y.returncode != 0: why = "no ci.yml at the head"
            else:
                if len(_HEAD_YML) > 64: _HEAD_YML.clear()
                _HEAD_YML[(repo, head)] = y.stdout; return y.stdout, ""
    except subprocess.TimeoutExpired: why = "git timed out"
    return None, why
def ci_head_label_trigger(repo, url, head):
    """t266: does the ci.yml AT THE PR HEAD run on a label? GitHub reads a pull_request workflow's triggers from the PR's own files,
    not from main, so a head that predates plan A never starts the full run the label asks for (12 Dec 16:41: #141, #125, #120 held
    in-progress with no run). True when unknown (no repo path or URL, no fetch, no object, no file): the old behaviour, with one
    log line every time (queue-30e, review L1: the early return logs too)."""
    t, why = ci_head_yml(repo, url, head)
    if t is not None: return ci_yml_runs_on_label(t)
    log(f"{repo}: ci.yml at {(head or '')[:8] or '?'}: label-trigger check unknown ({why}); treating the full-ci label as effective (t266)")
    return True
def ci_run_since(url, head, at):
    """t266: a CI run on the head created at or after the request time (a dispatch, or a label-started run), any status."""
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url or ""); since = _ci_ts(at) if at not in (None, "", "any") else None
    if not m or since is None: return False
    r = sh(["gh", "run", "list", "-R", m.group(1), "--commit", head, "--limit", "20", "--json", "createdAt,workflowName,conclusion"], timeout=60)
    if r.returncode != 0: return False
    try: runs = json.loads(r.stdout or "[]")
    except Exception: return False
    return any(x.get("workflowName") == SETTINGS.get("ci_workflow_name", "CI") and x.get("conclusion") != "skipped" and (_ci_ts(x.get("createdAt")) or 0) >= since for x in runs)
def _utc(ts): return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def ci_dispatch_after(at):
    """queue-30e: the earliest time the runner dispatches: the label time (ci-full-at is taken CI_REQUEST_SLACK_S before the label
    call) plus settings.ci_dispatch_delay_s (120 s), so a run the label did start (a ci.yml the parser misread) is listed by then and
    ci_run_since skips the dispatch. None when ci-full-at is not a time."""
    since = _ci_ts(at) if at not in (None, "", "any") else None
    return None if since is None else since + CI_REQUEST_SLACK_S + int(SETTINGS.get("ci_dispatch_delay_s", 120))
def ci_dispatch_full_once(id, url, head, repo=None):
    """queue-30e (T3, 12 Dec 2026 17:40, way (a)): the runner's one dispatch of ci.yml on the PR branch, for a plan-A full-ci PR whose
    head carries a ci.yml with no "labeled" trigger (state/<id>/ci-full-dispatch-needed == head). At most once per head: the head is
    written to state/<id>/ci-full-dispatched BEFORE the gh call, so a failure or a timeout (the run may still have started) is never
    retried; T3 looks. Only from the runner process, only after the label time (ci_dispatch_after), only when the head's ci.yml has
    workflow_dispatch, only when no CI run on the head newer than the label time exists (ci_run_since), only on the PR's own branch
    (same repository, its tip still `head`, not a trunk). Never cancels anything. Returns (kind, detail) for the note:
    "dispatched" (now or earlier at this head; detail = the time), "failed" (detail = gh's reason), "started" (a run exists: no
    dispatch), "wait" (detail = the earliest time), "impossible" (detail = why) or "no-dispatch" (the ci.yml has no workflow_dispatch)."""
    if sget(id, "ci-full-dispatch-needed") != head: return "impossible", "no dispatch is recorded as needed at this head"
    if sget(id, "ci-full-dispatched") == head:
        res = sget(id, "ci-full-dispatch-result") or ""
        return ("dispatched", res[3:]) if res.startswith("ok ") else ("failed", res.replace("failed: ", "", 1) or "no result recorded")
    at = sget(id, "ci-full-at"); after = ci_dispatch_after(at)
    if after is None: return "impossible", f"the label time (state/{id}/ci-full-at) is {at or 'missing'}"
    if time.time() < after: return "wait", _utc(after)
    repo = repo or (item_row(id) or {}).get("repo")
    t, why = ci_head_yml(repo, url, head)
    if t is None: return "impossible", f"the head's ci.yml is unreadable ({why})"
    if ci_yml_runs_on_label(t): return "impossible", "the head's ci.yml runs on the label after all (T3 looks)"
    if not ci_yml_has_dispatch(t): return "no-dispatch", ""
    if not _IS_RUNNER[0]: return "wait", "the runner's next label sync (only the runner process dispatches)"
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url or "")
    if not m: return "impossible", "the PR URL is not a github.com pull request"
    try: v = sh(["gh", "pr", "view", url, "--json", "headRefName,headRefOid,isCrossRepository"], timeout=60)
    except subprocess.TimeoutExpired: return "impossible", "gh pr view timed out (the next label sync tries again)"
    try: pv = json.loads(v.stdout or "{}") if v.returncode == 0 else None
    except Exception: pv = None
    if not isinstance(pv, dict): return "impossible", "gh pr view failed (the next label sync tries again)"
    br = str(pv.get("headRefName") or ""); trunk = (REPOS.get(repo) or {}).get("trunk") or "main"
    if br: sset(id, "ci-full-dispatch-branch", br)
    if pv.get("headRefOid") != head: return "impossible", f"the PR head moved to {str(pv.get('headRefOid') or '?')[:8]}"
    if pv.get("isCrossRepository") is not False: return "impossible", "the PR branch is not in the same repository (or gh did not say)"
    if not br or br == trunk: return "impossible", f"the PR branch is {br or 'unknown'}; the runner never dispatches on the trunk"
    cmd = ["gh"] + CI_DISPATCH_WORDS + ["-R", m.group(1), "--ref", br]
    if not gh_dispatch_ok(cmd): return "impossible", f"the branch name {br} is not one the runner may dispatch on"
    if ci_run_since(url, head, at): return "started", ""
    sset(id, "ci-full-dispatched", head); sset(id, "ci-full-dispatch-result", "failed: the gh call did not return")
    try:
        r = sh(cmd, timeout=60, ci_dispatch=True)
        ok, err = r.returncode == 0, (r.stderr or r.stdout or "").strip()[:160]
    except subprocess.TimeoutExpired: ok, err = False, "gh workflow run timed out (the run may still have started)"
    when = _utc(time.time())
    sset(id, "ci-full-dispatch-result", f"ok {when}" if ok else f"failed: {err or 'gh returned an error'}")
    log(f"{id}: dispatched ci.yml once on {br} (head {head[:8]}; its ci.yml predates plan A; label {at}): "
        + ("ok" if ok else f"failed: {err}; T3 dispatches by hand") + " (queue-30e)")
    return ("dispatched", when) if ok else ("failed", err or "gh returned an error")
def ci_dispatch_note(head, branch, started=False, at=None, kind=None, detail=""):
    """The item note while a plan-A full-ci PR whose head ci.yml predates plan A waits for its full run. The label time
    (state/<id>/ci-full-at) is printed (queue-30e, review L2)."""
    lt = f" (label time, state ci-full-at: {at})" if at else ""
    if started or kind == "started": return f"full CI requested at {head[:8]}{lt}: the dispatched run is queued or running; ready-to-merge follows its 8/8 (t266)"
    pre = f"full CI requested at {head[:8]}{lt}, but this head's own ci.yml predates plan A, so the full-ci label starts no run"
    b = branch or "see the PR"
    if kind == "dispatched": return f"{pre}; the runner dispatched ci.yml once on {b} at {detail}; the run is not listed yet; ready-to-merge follows its 8/8 (queue-30e)"
    if kind == "wait": return f"{pre}; the runner dispatches ci.yml once on {b} after {detail}, unless a CI run on the head newer than the label time exists; ready-to-merge follows 8/8 of that run (queue-30e)"
    if kind == "no-dispatch":
        return (f"{pre}, and it has no workflow_dispatch either, so no full run can be started at this head; T3: merge main into the branch "
                f"({b}; a normal merge commit, never a rebase) so the head gets plan A's ci.yml; the new head needs a new review round (queue-30e)")
    why = f"the runner's one dispatch failed ({detail})" if kind == "failed" else f"the runner cannot dispatch ({detail})" if kind == "impossible" else ""
    return (f"{pre}; {why + '; ' if why else ''}T3: dispatch ci.yml ONCE on the PR branch ({b}) after the label time, unless a CI run on the head newer than that "
            f"exists (if a dispatch is impossible: merge main into the branch); ready-to-merge follows 8/8 of that run (t266, queue-30e)")
def ci_full_gate(id, url, head, why, mode=None):
    """ready-to-merge only at 8/8 of the requested full run (ci_full_run_state; a two-tier run: the 7 of CI_TIER_FULL_JOBS,
    queue-45); in-progress while it is pending. A head whose own ci.yml predates plan A (ci-full-dispatch-needed): no run since
    the label time -> the runner's one dispatch (queue-30e). The notes name the rule with ci_full_words (`mode`: ci_mode)."""
    st = ci_full_run_state(id, url, head)
    words = ci_full_words(id, head, mode)
    if st == "pass": return "ready-to-merge", None
    if isinstance(st, list): return "needs-attention", f"full CI on {head[:8]} is not {words}: {', '.join(st)} failed or cancelled ({why})"
    if st == "pending" and sget(id, "ci-full-dispatch-needed") == head:
        at = sget(id, "ci-full-at")
        if ci_run_since(url, head, at): return "in-progress", ci_dispatch_note(head, sget(id, "ci-full-dispatch-branch"), True, at=at)
        kind, detail = ci_dispatch_full_once(id, url, head)
        return "in-progress", ci_dispatch_note(head, sget(id, "ci-full-dispatch-branch"), at=at, kind=kind, detail=detail)
    return "in-progress", f"full CI requested at {head[:8]}; ready-to-merge waits for {words} from the run the request started ({why}, t252 M1)"
def main_red(): return os.path.exists(MAIN_RED_FILE)
_MAIN_RED = {"logged": 0.0}
def main_red_note_sync(id):
    """t248: the item's note says "main is red" while MAIN-RED holds its label; the earlier note comes back when the file is gone."""
    if main_red() or sget(id, "note") != MAIN_RED_NOTE: return
    sset(id, "note", sget(id, "note-before-main-red") or ""); sdel(id, "note-before-main-red")
def ci_request_ok(id, head):
    """Task 1: both (every) reviews clean on the exact PR head and no fix round pending."""
    return bool(head) and sget(id, "reviewed-sha") == head and status(id) == "done" and not os.path.exists(P("state", id, "fix-pending.json"))
def ci_request_block_note(id, head, mode):
    """fix1: why full CI is not requested at `head`, with the real reason (an owner approval or T3's cleared note is not a clean
    review; the reviews saw another commit; a fix round is pending) and, for an approved or cleared item, the T3 step of the mode."""
    rs = sget(id, "reviewed-sha") or ""; st = status(id) or "queued"
    if os.path.exists(P("state", id, "fix-pending.json")): why = "a fix round is pending"
    elif rs != head: why = f"the last clean review saw {rs[:8] or 'no commit'}, not the PR head {head[:8]}"
    elif st != "done": why = f"the item is {st}, not done (not every reviewer is clean)"
    else: why = "the reviews are not clean on this head"
    who = "owner-approved" if owner_ok(id) else "cleared by T3" if sget(id, "cleared") else ""
    if not who: return f"full CI not requested: {why} (queue-30)"
    step = (f"add the full-ci label by hand once the light run on {head[:8]} has finished; the label then waits for {ci_full_words(id, head, mode)} of that run" if mode in CI_LABEL_MODES
            else f"write the full head SHA ({head[:8]}...) into state/{id}/ci-full-sha and the UTC time (or any, if the PR is already out of draft) into state/{id}/ci-full-at, then take the PR out of draft; the label then waits for 8/8 of that run")
    return (f"{who} (kept), but the runner asks full CI only on a clean review of the exact head: {why}. "
            f"An approval never stands in for CI (queue-23). T3: {step} (queue-30, docs/ci-policy.md)")
def ci_runner_requested(id, head):
    """A full-CI request the runner itself made at `head` (trunk, plan-a or two-tier: ci-full-sha with ci-full-at). A manual-mode record
    (ci-full-sha and ci-full-needed, no ci-full-at: the runner started nothing) is not one, so when the trunk-mode or plan-A
    patch lands, a PR whose reviews were clean before the switch gets its request at the same head (fix round 2)."""
    return bool(head) and sget(id, "ci-full-sha") == head and bool(sget(id, "ci-full-at"))
def ci_withdraw_before_push(id, it):
    """Before the runner pushes a new head to a PR that carries a full-CI request, the request is withdrawn first, so the push runs
    the light layout and the new head gets its own request once its reviews are clean (one full run per reviewed head):
    plan-a and two-tier: the full-ci label is removed; trunk: ready-to-merge is removed and the PR goes back to draft. Neither is
    a CI trigger."""
    url = sget(id, "pr")
    if not url or not ci_policy_repo(it): return
    mode = ci_mode(it["repo"])
    if mode == "manual": return
    if mode == "unknown" and not sget(id, "ci-full-at"): return   # fix1: no runner request was ever made: nothing to withdraw
    info = pr_info(url)
    if not info or info.get("state") != "OPEN": return
    have = {l["name"] for l in info.get("labels", [])}
    # fix1: mode unknown (main's ci.yml unreadable) with a runner request on record: withdraw both ways (neither is a CI trigger)
    want_drop = ["full-ci"] if mode in CI_LABEL_MODES else ["ready-to-merge"] if mode == "trunk" else ["full-ci", "ready-to-merge"]
    drop = [l for l in want_drop if l in have]
    if drop:
        r = sh(["gh", "pr", "edit", url] + [x for l in drop for x in ("--remove-label", l)], timeout=60)
        log(f"{id}: before the push: removed {', '.join(drop)} on {url} ({'ok' if r.returncode == 0 else 'failed: ' + r.stderr.strip()[:120]}; queue-30)")
    if mode in ("trunk", "unknown") and not info.get("isDraft"):
        r = sh(["gh", "pr", "ready", url, "--undo"], timeout=60)
        log(f"{id}: before the push: {url} back to draft so the new head runs light CI ({'ok' if r.returncode == 0 else 'failed'}; queue-30)")
def full_ci_in_progress(id, slug, head):
    """A CI workflow run on `head` that is not finished and is a full run: dispatched, a push run, or on a head the runner asked
    full CI for itself (ci_runner_requested: ci-full-sha with ci-full-at). The run id, "" when none, None when gh cannot tell."""
    r = sh(["gh", "run", "list", "-R", slug, "--commit", head, "--limit", "50", "--json", "databaseId,status,workflowName,event,headSha"], timeout=60)
    if r.returncode != 0: return None
    try: runs = json.loads(r.stdout or "[]")
    except Exception: return None
    wf = SETTINGS.get("ci_workflow_name", "CI"); asked = ci_runner_requested(id, head)   # fix1: a manual-mode record started no run
    for x in runs:
        if x.get("workflowName") == wf and x.get("status") in CI_RUNNING and x.get("headSha", head) == head and (asked or x.get("event") in ("workflow_dispatch", "push")):
            return str(x.get("databaseId") or "?")
    return ""
def merge_main_hold(it, wt, branch, base):
    """Task 4: a push whose new commits only merge origin/<base> (no commit of its own) waits while a full CI run is in progress on
    the PR's current head, unless the PR is conflicting (mergeStateStatus DIRTY). The reason, or None to push."""
    id = it["id"]; url = sget(id, "pr")
    if not url or not ci_policy_repo(it): return None
    new = git(wt, "rev-list", f"origin/{branch}..HEAD")
    if new.returncode != 0 or not new.stdout.strip(): return None
    own = git(wt, "rev-list", "--no-merges", f"origin/{branch}..HEAD", f"^origin/{base}")
    if own.returncode != 0 or own.stdout.strip(): return None   # the push carries real work (fixes): it goes out
    v = sh(["gh", "pr", "view", url, "--json", "headRefOid,mergeStateStatus"], timeout=60)
    try: pv = json.loads(v.stdout or "{}") if v.returncode == 0 else {}
    except Exception: pv = {}
    head = pv.get("headRefOid") or ""
    if not head or pv.get("mergeStateStatus") == "DIRTY": return None
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url)
    rid = full_ci_in_progress(id, m.group(1), head) if m else None
    if not rid: return None
    return f"merge-main update not pushed: full CI run {rid} is in progress on the PR head {head[:8]} and the PR is not conflicting (queue-30 task 4); the merge commit stays unpushed in the worktree and nothing pushes it by itself: T3 pushes it, or runs `bqueue retry {id}`, after run {rid} ends"
MAIN_RED_LINE_RE = re.compile(r"^(.+?) ([0-9a-f]{7,40}) (\S+) (https://\S+)\s*$")
def main_red_runs():
    """The failing runs listed in MAIN-RED: (workflow, sha, conclusion, url)."""
    try: text = open(MAIN_RED_FILE, encoding="utf-8", errors="replace").read()
    except OSError: return []
    return [m.groups() for m in (MAIN_RED_LINE_RE.match(l.strip()) for l in text.splitlines()) if m]
def main_red_report(repo="BLOOM"):
    """t248: reports/<date>/main-red-<sha>.md, written once per failing main commit: the failing run URLs and the files the merge
    that broke main changed (first-parent diff; read-only git in the runner's checkout, one fetch if the commit is not there)."""
    runs = main_red_runs()
    if not runs: return None
    sha = runs[0][1]
    if glob.glob(P("reports", "*", f"main-red-{sha}.md")): return None
    path = (REPOS.get(repo) or {}).get("path") or ""; files, subject = [], ""
    if path and os.path.isdir(path):
        if git(path, "cat-file", "-e", sha + "^{commit}").returncode != 0: git(path, "fetch", "-q", "origin", (REPOS.get(repo) or {}).get("trunk") or "main")
        lg = git(path, "log", "-1", "--format=%H %s", sha)
        if lg.returncode == 0: subject = lg.stdout.strip()
        d = git(path, "diff", "--name-only", f"{sha}^1", sha)
        if d.returncode == 0: files = [x for x in d.stdout.splitlines() if x.strip()]
    out = os.path.join(report_dir(), f"main-red-{sha}.md")
    L = [f"# P0: main red at {sha} ({repo})", "", f"- Seen: {now_s()} (MAIN-RED, hooks/main-watch.sh)",
         "- Rule (t248): every push to main must be fully green; a red main is a P0 fix-forward. No PR gets ready-to-merge and no",
         "  full CI is requested until MAIN-RED is gone. The runner does not queue the fix: T3 decides the areas and the model.", "",
         "## Failing runs", ""] + [f"- {w} {s} {c}: {u}" for w, s, c, u in runs] + ["", "## The merge that broke it", "",
         f"- Commit: {subject or sha + ' (not readable in the local checkout)'}", ""] + ([f"- {f}" for f in files] or ["- (changed files not readable)"])
    open(out, "w").write(scrub("\n".join(L) + "\n"))
    log(f"P0: main red at {sha}: wrote {relhome(out)} ({len(runs)} failing run(s), {len(files)} changed file(s))")
    return out
def main_red_tick(now=None):
    """Every loop: one log line per hour while MAIN-RED exists, and its report once per failing commit."""
    if not main_red(): _MAIN_RED["logged"] = 0.0; return None
    now = now or time.time()
    if now - _MAIN_RED["logged"] >= 3600:
        _MAIN_RED["logged"] = now
        log("MAIN-RED: main is red; no BLOOM PR gets ready-to-merge and no full CI is requested until it is gone (t248)")
    return main_red_report()
