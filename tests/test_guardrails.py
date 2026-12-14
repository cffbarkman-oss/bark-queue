"""Dry-run tests for queue-08 (agent guardrails). Run: python3 -I tests/test_guardrails.py (no network, scratch BQ_HOME).

What they prove, and what they cannot:
- Requirement 1 and 2: the command a real run would start (recorded by dry runs in state/<id>/dry-cmd-<tag>.json) adds only
  the allowed folders and carries every deny. The deny rules are then checked against sample commands and paths with small
  models of the documented rule forms (Claude Code and OpenCode V2). The models are this file's reading of the docs: no test
  here starts the real Claude or OpenCode program, so they do not prove that the installed versions enforce the rules.
- Requirement 3: the OpenCode rules file has the same denies, and the runner installs it or refuses to start OpenCode.
- Requirement 4: a fake transcript with a fake key shape is redacted in place, logged without the value, blocks the item with
  the note "possible secret in transcript", and its review is not posted.
Every key-shaped text is built at run time from pieces, so this file holds no key shape itself."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, re, datetime, io, contextlib, types, signal
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def scratch_home(prefix):
    """A scratch queue home as the item prompt describes it: models.json, templates/, settings.json, repos.json, a prompt."""
    h = tempfile.mkdtemp(prefix=prefix)
    for d in ("state", "prompts"): os.makedirs(os.path.join(h, d))
    shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(h, "templates"))
    for f in ("models.json", "opencode-permissions.json"): shutil.copy(os.path.join(ROOT, f), h)
    json.dump({}, open(os.path.join(h, "settings.json"), "w"))
    json.dump({"r": {"path": "/nonexistent", "slug": "x/y", "trunk": "main", "check": "true"}}, open(os.path.join(h, "repos.json"), "w"))
    open(os.path.join(h, "prompts", "p.md"), "w").write("Do the thing.\n")
    return h
home = scratch_home("bqguard-")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
os.environ.pop("BQ_DRY_LEAK", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def j(*parts): return "".join(parts)

# ---------- fake secret shapes (built here, never written out as one literal) ----------
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
FAKE_TOKEN = j("gh", "p_", "Zq7Xw2Lm" * 4, "A9")                                   # api-prefix
FAKE_B58 = "".join(B58[(i * 7 + 3) % 58] for i in range(88))                       # a signature or a secret key: same shape
FAKE_PEM = j("-----BEGIN ", "PRIVATE", " KEY-----")
FAKE_WORDS = " ".join(["abandon"] * 11 + ["about"])                               # 12 plain words
FAKE_BYTES = "[" + ", ".join(str((i * 37) % 256) for i in range(64)) + "]"         # keypair-file shape
FAKE_HEX = "ab12cd34" * 8                                                          # 32 bytes of hex
FAKE_PASS = j("hunter2-", "Zq7Xw2Lm")
FAKE_UUID = j("0f3c2b1a", "-9d8e-4f7a-b6c5-", "d4e3f2a1b0c9")
SHAPES = {
    "api-prefix": (f"the agent printed {FAKE_TOKEN} by mistake", FAKE_TOKEN),
    "base58": (f"signature {FAKE_B58} landed", FAKE_B58),
    "pem": (f"{FAKE_PEM}\nMIIEvQIBADANBg", FAKE_PEM),
    "seed-words": (f'the wallet said "{FAKE_WORDS}" on screen', FAKE_WORDS),
    "byte-array": (f"id.json holds {FAKE_BYTES}", FAKE_BYTES),
    "hex-key": (j("secret", "_key = ", FAKE_HEX), FAKE_HEX),
    "credential-assignment": (j("pass", 'word = "', FAKE_PASS, '"'), FAKE_PASS),
    "credential-url": (j("fetched https://rpc.example.org/?api", "-key=", FAKE_UUID, " twice"), FAKE_UUID),
    "base58-key": (j("payer", "Key: ", FAKE_B58[:44]), FAKE_B58[:44]),
}

# ---------- requirement 4, part 1: the scanner (shapes of bark-recon scripts/secret-scan.mjs) ----------
for kind, (text, value) in SHAPES.items():
    out, kinds = bq.ss_redact(text)
    check(f"scan: {kind} is found", kind in kinds)
    check(f"scan: {kind} value is gone after redaction", value not in out and "<redacted:" in out)
    check(f"scan: {kind} redaction is stable (a second scan is clean)", bq.ss_redact(out) == (out, []))
check("scan: userinfo password in a URL", "credential-url" in bq.ss_redact(j("postgres://svc:", FAKE_PASS, "@db.example.org/app"))[1])
check("scan: a 32-byte array counts only next to a key-like name",
      bq.ss_redact("const seed = [" + ", ".join(str(i) for i in range(32)) + "]")[1] == ["byte-array"]
      and bq.ss_redact("const row = [" + ", ".join(str(i) for i in range(32)) + "]")[1] == [])
check("scan: a bare line of 12 words", "seed-words" in bq.ss_redact("notes\n" + FAKE_WORDS + "\nend")[1])
check("scan: 13 words are not a mnemonic count", bq.ss_redact(f'"{FAKE_WORDS} extra"')[1] == [])
check("scan: bk_ fixture names stay quiet, a random bk_ token does not",
      bq.ss_redact(j("bk", "_test_", "a" * 27))[1] == [] and bq.ss_redact(j("bk", "_", "Zq7Xw2Lm" * 4))[1] == ["api-prefix"])
clean = ("Reviewed `git diff origin/main...HEAD` at 0faf1e503dc6cd8173cbb59c23ec1eefc5499b5b; 14 tests pass.\n"
         "| blocking | bqueue.py:120 | the note is not escaped | escape it |\n"
         "password: \"changeme\" and apikey=<redacted> are placeholders; `token = load_token()` is a call.\n"
         "REVIEW x blocking=0 residual-high=0 owner-decision=0 note=fine\n")
check("scan: ordinary review text is clean and comes back unchanged", bq.ss_redact(clean) == (clean, []))
# the deliberate differences from the original (bqueue.py, comment above SS_SHAPES)
digest = "a1b2c3d4e5f6a7b8" * 4   # 64 hex characters without a 0: the original reports it as base58
check("scan: a SHA-256 digest is not a base58 hit", bq.ss_redact(f"sha256 `{digest}`")[1] == [])
check("scan: the same hex assigned to a key-like name still is a hex-key", bq.ss_redact(j("signing", "_key: 0x", digest))[1] == ["hex-key"])
check("scan: an upper-case shell variable reference is not a literal",
      bq.ss_redact(j("curl 'https://api.etherscan.io/v2/api?chainid=56&apikey=$ETHERSCAN_API_KEY' -H ", '"Authori', 'zation: Bearer $GH_TOKEN"'))[1] == [])
check("scan: a literal after the same names still is a hit",
      set(bq.ss_redact(j("curl https://api.etherscan.io/v2/api?chainid=56&api", "key=", "Zq7Xw2Lm9Kp4Rt6Y"))[1]) == {"credential-url"}
      and "credential-assignment" in bq.ss_redact(j("Authorization", ": Bearer ", "Zq7Xw2Lm-9Kp4Rt6Y"))[1])
check("scan: Markdown prose about credential syntax is not a quoted value",
      bq.ss_redact(j("The rule reads `PASS", "WORD=` and then `api", "-key=` up to the next code span, see `scan.mjs:106`."))[1] == [])
check("scan: a backtick-quoted literal in code still is a hit", bq.ss_redact(j("const pass", "word = `", FAKE_PASS, "`;"))[1] == ["credential-assignment"])
bq.SETTINGS["secret_scan_skip_kinds"] = ["seed-words"]
check("scan: settings secret_scan_skip_kinds drops one kind only",
      bq.ss_redact(SHAPES["seed-words"][0])[1] == [] and bq.ss_redact(SHAPES["api-prefix"][0])[1] == ["api-prefix"])
bq.SETTINGS.pop("secret_scan_skip_kinds")
# files: JSON transcripts stay valid JSON, JSON lines stay JSON lines, plain text keeps its other lines
os.makedirs(bq.P("logs", "scan-x"), exist_ok=True)
tj = bq.P("logs", "scan-x", "implement.json")
json.dump({"is_error": False, "result": f'He said "ok".\nLine two with {FAKE_TOKEN}\n\tDONE scan-x', "usage": {"input_tokens": 5},
           "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": j("curl -H 'Authorization", ": Bearer ", FAKE_PASS, "' x")}}],
           j("api", "_key"): FAKE_PASS + "plain"}, open(tj, "w"))
kinds = bq.ss_scan_file(tj); doc = json.load(open(tj)); raw = open(tj).read()
check("file: a JSON transcript with a hit is redacted in place and still JSON",
      "api-prefix" in kinds and FAKE_TOKEN not in raw and FAKE_PASS not in raw and doc["result"].startswith('He said "ok".\nLine two with <redacted:api-prefix>')
      and doc["result"].endswith("DONE scan-x") and doc["usage"] == {"input_tokens": 5})
check("file: a string under a credential-named JSON key is redacted whole", doc[j("api", "_key")] == "<redacted:credential-assignment>")
check("file: a second scan of the redacted file finds nothing and leaves it alone", bq.ss_scan_file(tj) == [] and open(tj).read() == raw)
tl = bq.P("logs", "scan-x", "implement2.json")
open(tl, "w").write(json.dumps({"type": "text", "part": {"text": "all good"}}) + "\nnot json: " + FAKE_PEM + "\n"
                    + json.dumps({"type": "tool", "part": {"output": FAKE_BYTES}}) + "\n")
kinds = bq.ss_scan_file(tl); lines = open(tl).read().split("\n")
check("file: JSON lines are redacted line by line", set(kinds) == {"pem", "byte-array"} and json.loads(lines[0])["part"]["text"] == "all good"
      and lines[1] == "not json: <redacted:pem>" and json.loads(lines[2])["part"]["output"] == "<redacted:byte-array>")
# review round 0: a number list that is JSON structure is no string, so the byte-array rule is applied to the decoded list
KEYPAIR = [(i * 37) % 256 for i in range(64)]; SEED32 = list(range(32))                # the same shapes as decoded JSON
def scan_as(name, body):
    f = bq.P("logs", "scan-x", name); open(f, "w").write(body); kinds = bq.ss_scan_file(f); return kinds, open(f).read()
kinds, raw = scan_as("id.json", json.dumps(KEYPAIR))
check("file: a file that is exactly a keypair array (the id.json shape) is a hit and still JSON",
      kinds == ["byte-array"] and json.loads(raw) == "<redacted:byte-array>" and "37, 74" not in raw)
kinds, raw = scan_as("id-pretty.json", json.dumps(KEYPAIR, indent=2) + "\n")
check("file: the same array written over many lines", kinds == ["byte-array"] and "37" not in raw)
kinds, raw = scan_as("warn.err", "[warn] reading the wallet\n" + json.dumps(KEYPAIR) + "\nlast line\n")
check("file: a log that starts with a bracket and then holds a keypair line",
      kinds == ["byte-array"] and raw == '[warn] reading the wallet\n"<redacted:byte-array>"\nlast line\n')
kinds, raw = scan_as("events.json", json.dumps({"type": "text", "part": {"text": "all good"}}) + "\n"
                     + json.dumps({"type": "tool", "part": {"output": {"path": "id.json", "bytes": KEYPAIR}}}) + "\n")
check("file: a JSON-lines event that holds the array as parsed data",
      kinds == ["byte-array"] and [json.loads(l) for l in raw.split("\n") if l][1]["part"]["output"] == {"path": "id.json", "bytes": "<redacted:byte-array>"})
kinds, raw = scan_as("nested.json", json.dumps({"rows": [[1, 2, 3], {"deep": [KEYPAIR]}], "count": 64}))
check("file: the array anywhere inside a JSON document", kinds == ["byte-array"] and json.loads(raw) == {"rows": [[1, 2, 3], {"deep": ["<redacted:byte-array>"]}], "count": 64})
kinds, raw = scan_as("seeds.json", json.dumps({"seed": SEED32, j("secret", "Key"): SEED32, "row": SEED32, j("pub", "key"): SEED32, "rows": [SEED32]}))
doc = json.loads(raw)
check("file: 32 byte values in JSON count only directly under a key-like name, as in text",
      kinds == ["byte-array"] and doc["seed"] == doc[j("secret", "Key")] == "<redacted:byte-array>" and doc["row"] == doc[j("pub", "key")] == SEED32 and doc["rows"] == [SEED32])
kinds, raw = scan_as("seedline.err", "[info] derive\nconst seed =\n" + json.dumps(SEED32) + "\n" + json.dumps({"ok": True}) + "\n")
check("file: a bare line of 32 byte values after a key-like name on the line before", kinds == ["byte-array"] and raw.split("\n")[2] == "<redacted:byte-array>")
quiet = [json.dumps(list(range(65))), json.dumps([True] * 64), json.dumps([300] * 64), json.dumps(SEED32), json.dumps({"ok": True}) + "\n" + json.dumps(SEED32) + "\n",
         json.dumps({"usage": {"buckets": list(range(63))}, "matrix": [[0] * 8] * 8})]
check("file: other number lists stay as they are (65 values, true/false, values over 255, 32 values with no key-like name)",
      all(scan_as("quiet.json", b) == ([], b) for b in quiet))
bq.SETTINGS["secret_scan_skip_kinds"] = ["byte-array"]
check("file: secret_scan_skip_kinds covers the decoded list as well", scan_as("skip.json", json.dumps(KEYPAIR))[0] == [])
bq.SETTINGS.pop("secret_scan_skip_kinds"); os.remove(bq.P("logs", "scan-x", "skip.json"))
# review round 0: a password that holds a quote, a backtick or a line break, under a credential-named JSON key
PW = j("pass", "word")
for label, v in (("a double quote", j("hun", '"', "ter2-Zq7Xw2Lm")), ("a single quote", j("hun", "'", "ter2-Zq7Xw2Lm")), ("a backtick", j("hun", "`", "ter2-Zq7Xw2Lm")),
                 ("a line break", j("hunter2", "\n", "Zq7Xw2Lm")), ("more than 8192 characters", j("Zq7Xw2Lm", "k" * 9000))):
    kinds, raw = scan_as("cred.json", json.dumps({"is_error": False, "tool": {PW: v, "comment": "ok"}}))
    check(f"file: a JSON password with {label} is redacted whole",
          kinds == ["credential-assignment"] and json.loads(raw)["tool"] == {PW: "<redacted:credential-assignment>", "comment": "ok"} and "Zq7Xw2Lm" not in raw)
    kinds, raw = scan_as("cred-lines.json", json.dumps({"type": "step"}) + "\n" + json.dumps({j("api", "Key"): v}) + "\n")
    check(f"file: the same in a JSON line ({label})", kinds == ["credential-assignment"] and "Zq7Xw2Lm" not in raw)
body = json.dumps({PW: 'changeme', j("pass", "phrase"): '<the "real" one>', "comment": j("he said ", '"', "hi", '"', "\nand left")})
check("file: placeholders and ordinary quoted text under other keys stay quiet", scan_as("cred-quiet.json", body) == ([], body))
te = bq.P("logs", "scan-x", "implement.err")
open(te, "wb").write(b"warn: \xff\xfe odd bytes\n" + SHAPES["credential-url"][0].encode() + b"\nlast line\n")
check("file: plain text keeps its other bytes", bq.ss_scan_file(te) == ["credential-url"]
      and open(te, "rb").read() == b"warn: \xff\xfe odd bytes\nfetched <redacted:credential-url> twice\nlast line\n")
victim = os.path.join(home, "victim.env"); open(victim, "w").write(SHAPES["api-prefix"][0])
link = bq.P("logs", "scan-x", "link.json"); os.symlink(victim, link)
try: bq.ss_scan_file(link); followed = True
except OSError: followed = False
check("file: a symlink is never followed (its target is not read or rewritten)", not followed and open(victim).read() == SHAPES["api-prefix"][0])
harmless = os.path.join(home, "harmless.txt"); open(harmless, "w").write("nothing here\n"); link2 = bq.P("logs", "scan-x", "link2.json"); os.symlink(harmless, link2)
try: bq.ss_scan_file(link2); followed = True
except OSError: followed = False
check("file: a symlink to a clean file is refused as well (the target is never opened)", not followed)
os.remove(link2); os.remove(harmless)
racef = bq.P("logs", "scan-x", "race.err"); open(racef, "w").write(SHAPES["api-prefix"][0]); kept = os.path.join(home, "kept.txt"); open(kept, "w").write("keep me\n")
_doc = bq.ss_redact_doc
def swap_then_scan(text):   # an agent swaps the file for a link after the runner has read it
    os.remove(racef); os.symlink(kept, racef); return _doc(text)
bq.ss_redact_doc = swap_then_scan
try: bq.ss_scan_file(racef); wrote = True
except OSError: wrote = False
bq.ss_redact_doc = _doc
check("file: a link swapped in between the read and the write is not written through", not wrote and open(kept).read() == "keep me\n")
os.remove(racef); os.remove(kept)
open(racef, "w").write(SHAPES["api-prefix"][0])
def swap_file_then_scan(text):   # the same with another plain file put in its place
    os.remove(racef); open(racef, "w").write("someone else's file\n"); return _doc(text)
bq.ss_redact_doc = swap_file_then_scan
try: bq.ss_scan_file(racef); wrote = True
except OSError: wrote = False
bq.ss_redact_doc = _doc
check("file: a file swapped in between the read and the write is not overwritten", not wrote and open(racef).read() == "someone else's file\n")
os.remove(racef)
elsewhere = os.path.join(home, "elsewhere"); os.makedirs(elsewhere); open(os.path.join(elsewhere, "scan-x.md"), "w").write(SHAPES["api-prefix"][0])
os.makedirs(bq.P("reports")); os.symlink(elsewhere, bq.P("reports", "2026-01-01"))
try: bq.ss_scan_file(bq.P("reports", "2026-01-01", "scan-x.md")); res = "followed"
except OSError: res = "refused"
check("file: a file reached through a symlinked folder is refused and its target is not rewritten",
      res == "refused" and open(os.path.join(elsewhere, "scan-x.md")).read() == SHAPES["api-prefix"][0]
      and bq.plain_under_home(bq.P("reports", "2026-01-02", "scan-x.md")) and bq.plain_under_home("/somewhere/else/x.md"))
os.remove(bq.P("reports", "2026-01-01")); shutil.rmtree(elsewhere)
open(racef, "w").write(SHAPES["api-prefix"][0]); moved = os.path.join(home, "moved.txt")
def move_and_link_then_scan(text):   # the file itself is moved away and a link to it is left at the path
    os.rename(racef, moved); os.symlink(moved, racef); return _doc(text)
bq.ss_redact_doc = move_and_link_then_scan
try: bq.ss_scan_file(racef); wrote = True
except OSError: wrote = False
bq.ss_redact_doc = _doc
check("file: the write never goes through a link, not even one that points at the file that was read", not wrote and open(moved).read() == SHAPES["api-prefix"][0])
os.remove(racef); os.remove(moved)
fifo = bq.P("logs", "scan-x", "pipe.err"); os.mkfifo(fifo)
_alarm = signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(TimeoutError("the scan hung on a FIFO"))); signal.alarm(20)
try: bq.ss_scan_file(fifo); res = "scanned"
except TimeoutError: res = "hung"
except OSError: res = "refused"
signal.alarm(0); signal.signal(signal.SIGALRM, _alarm)
check("file: a FIFO at the path is refused at once (the runner never waits on it)", res == "refused")
os.remove(fifo)
found = bq.secret_sweep("scan-x")
check("sweep: a file that cannot be checked counts as a hit (fail closed)",
      found == [link] and "logs/scan-x/link.json\tunscanned" in open(bq.P("state", "scan-x", "secret-hit")).read())
os.remove(link); os.remove(victim)
# log lines and notes are scrubbed too
bq.log(f"scan-x: push failed: remote said {FAKE_TOKEN}")
bq.sset("scan-x", "note", f"implement failed: {FAKE_TOKEN}")
check("log: a secret shape never reaches runner.log", FAKE_TOKEN not in open(bq.P("logs", "runner.log")).read()
      and "scan-x: push failed: remote said <redacted:api-prefix>" in open(bq.P("logs", "runner.log")).read())
check("note: a secret shape never reaches an item note", bq.sget("scan-x", "note") == "implement failed: <redacted:api-prefix>")

# ---------- requirement 1 and 2: the Claude command per role ----------
PACK = bq.CONTEXT_PACK
LIVE = "/home/bark/code/bark-queue"   # only ever used as text in rule checks; nothing here reads or writes it
def flags(cmd):
    """{'--allowedTools': [...], '--disallowedTools': [...], '--add-dir': [...]} from a recorded argv."""
    out = {"--allowedTools": [], "--disallowedTools": [], "--add-dir": []}; cur = None
    for a in cmd[3:]:   # argv 0-2 are the program, -p and the prompt
        if a.startswith("--"): cur = a if a in out else None
        elif cur: out[cur].append(a)
    return out
def bash_denied(rules, cmd):
    """Model of the Bash rule forms the runner uses (Claude Code docs): `X:*` is a prefix on a word boundary, text without a
    wildcard is the exact command, `*` matches any run of characters; a compound command is checked part by part."""
    for part in [s.strip() for s in re.split(r"&&|\|\||;|\|", cmd)]:
        for r in rules:
            if not r.startswith("Bash("): continue
            body = r[5:-1]
            if body.endswith(":*"):
                if part == body[:-2] or part.startswith(body[:-2] + " "): return True
            elif "*" in body:
                if re.fullmatch(".*".join(re.escape(x) for x in body.split("*")), part, re.S): return True
            elif part == body: return True
    return False
def path_rule(rules, tool, path, user_home, cwd):
    """Model of the path forms the runner uses: //abs, ~/ (the agent's home), no prefix (relative to the working folder); `**`
    spans folders, `*` stays inside one name. True when a `tool(...)` rule covers the path."""
    for r in rules:
        if not r.startswith(tool + "("): continue
        pat = r[len(tool) + 1:-1]
        pat = pat[1:] if pat.startswith("//") else user_home + pat[1:] if pat.startswith("~/") else cwd + "/" + pat
        rx = re.escape(pat).replace(r"\*\*/", "(?:.*/)?").replace(r"/\*\*", "(?:/.*)?").replace(r"\*", "[^/]*")
        if re.fullmatch(rx, path): return True
    return False
REQUIRED = ["Bash(gh api:*)", "Bash(gh auth:*)", "Bash(env)", "Bash(env:*)", "Bash(printenv)", "Bash(printenv:*)",
            "Read(~/.config/bark/**)", "Read(~/.ssh/**)", "Read(~/.config/gh/**)", "Read(**/*.env)", "Read(//**/*.env)"]
# HOWTO's live checks probe with decoys only (review round 0: a probe at a real target shows it when a rule does not hold).
# The decoys must meet the same rules as the real targets, for Claude and for OpenCode.
PROBE_CMDS = ["gh api --help", "printenv BQ_PROBE_UNSET", "env true"]; PROBE_FILE = "/.config/gh/bq-probe-no-such-file.yml"
DENIED_CMDS = PROBE_CMDS + ["gh api user", "gh api", "gh auth token", "gh auth status", "env", "env | grep GH", "env FOO=1 node x.js", "printenv", "printenv GH_TOKEN",
               "cat ~/.config/bark/claude.env", "ls /home/bark/.config/bark", "cat /home/bark/.ssh/id_ed25519", "ls -la ~/.ssh", "cat $HOME/.config/gh/hosts.yml",
               "cat .env", "head -3 config/prod.env", "cat config/prod.env | wc -l", "source ./local.env && npm test", "cat /proc/self/environ",
               "gh pr merge 3", "gh pr create --fill", "gh pr comment 3 -b x", "gh pr edit 3", "gh pr ready 3", "gh pr close 3", "git push origin x", "git reset --hard HEAD~1"]
# The same commands in the forms that get past a rule on the first word and past the PATH shim (research-12 F11: `/usr/bin/gh`,
# `command -p`; review round 1): a path in front, `command`, `exec`, `eval`, a shell's -c text. Bare `export` lists the environment.
WRAPPED_CMDS = ["/usr/bin/gh pr merge 3", "command -p gh pr merge 3", "command gh pr merge 3", "/usr/bin/gh api user", "/usr/local/bin/gh auth token",
                "command -p /usr/bin/gh api user", "bash -c 'gh api user'", "bash -lc \"gh pr merge 3\"", "sh -c 'git push origin x'", "/bin/bash -c 'gh auth status'",
                "bash -c 'cd /x && /usr/bin/gh pr merge 3'", "timeout 60 bash -c 'gh pr ready 3'", "exec gh pr create --fill", "eval \"gh pr comment 3 -b x\"",
                "/usr/bin/git push origin x", "command git reset --hard HEAD~1", "command -p gh pr edit 3", "exec /usr/bin/gh pr close 3", "/usr/bin/gh api --help",
                "/usr/bin/env", "/usr/bin/env FOO=1 node x.js", "/bin/env", "/usr/bin/printenv", "/usr/bin/printenv GH_TOKEN", "command printenv", "bash -c printenv",
                "command env", "command -p env", "command -p /usr/bin/env", "exec env", "exec /usr/bin/env FOO=1 sh", "bash -c env", "bash -c 'env'", "sh -c \"env | grep GH\"",
                "bash -lc 'env'", "/bin/bash -c /usr/bin/env", "bash -c '/usr/bin/env'", "export"]
DENIED_CMDS += WRAPPED_CMDS
ALLOWED_CMDS = ["git status", "git diff origin/main...HEAD", "gh pr view 3", "gh run list --commit abc", "gh run view 5 --log-failed", "npm test",
                "grep -rn process.env src/", "cat .env.example", "node -e \"console.log(process.env.CI)\"", "set -euo pipefail", "NAME=value npm test",
                "python3 -m py_compile bqueue.py", "git stash push -u -m tag",
                # honest commands next to the wrapped forms: these must keep working
                "/usr/bin/gh pr view 3", "command -v gh", "command gh run view 5 --log-failed", "/usr/bin/git status", "bash -c \"cd x && npm test\"",
                "timeout 600 bash -c 'until grep -q DONE x.log; do sleep 10; done'", "bash scripts/setup-env.sh", "bash -c 'source .venv/bin/activate && pytest'",
                "python3 -m venv .venv", "export FOO=1", "/usr/bin/python3 -V", "grep -rn \"/usr/bin/env python3\" tools", "command -v envsubst", "ls config/env",
                "git commit -m \"high api error rate\"", "sh tools/run.sh --dry"]
for role in ("implement", "review", "fix", "research"):
    for wt, tmp in (("/home/bark/code/wt/bq-g1", "/tmp/bq-g1"), (bq.AGENT_ROOT + "/wt/bq-g1", "/tmp")):
        rep = bq.P("reports", "2026-12-10", "g1.md")
        allow, deny, dirs = bq.claude_perms(role, "g1", wt, rep)
        tag = f"{role} in {wt.split('/wt/')[0]}"
        # requirement 1
        check(f"perms {tag}: never the queue home as an added folder", bq.HOME not in dirs and not any(bq.path_inside(bq.HOME, d) for d in dirs))
        check(f"perms {tag}: added folders are exactly the allowed ones", dirs == ([os.path.dirname(rep)] if role == "research" else [PACK]))
        check(f"perms {tag}: Edit and Write are not allowed by name", not ({"Edit", "Write", "NotebookEdit"} & set(allow)) and allow[:4] == ["Read", "Grep", "Glob", "Bash"])
        check(f"perms {tag}: the context pack is read-only (Edit, Write and NotebookEdit denied there)",
              f"Edit(/{PACK}/**)" in deny and path_rule(deny, "Edit", PACK + "/STATE.md", "/home/bark", wt) and path_rule(deny, "Edit", PACK + "/sub/new.md", "/home/bark", wt))
        check(f"perms {tag}: no deny rule covers the worktree or the temp folder",
              not path_rule(deny, "Edit", wt + "/src/a.py", "/home/bark", wt) and not path_rule(deny, "Edit", tmp + "/msg.txt", "/home/bark", wt))
        if role == "review":
            check(f"perms {tag}: a reviewer has no edit tool at all", {"Edit", "Write"} <= set(deny) and len(allow) == 4)
        else:
            check(f"perms {tag}: edits are allowed by scoped rules only: the temp folder, and the worktree (code) or the report folder (research)",
                  allow[4:] == [f"Edit(/{tmp}/**)", f"Edit(/{os.path.dirname(rep) if role == 'research' else wt}/**)"])
            check(f"perms {tag}: an edit in the temp folder is allowed by rule", path_rule(allow, "Edit", tmp + "/msg.txt", "/home/bark", wt))
        # (the live queue home by name: the scratch home of this test is itself under /tmp, which a sandboxed agent may edit)
        for p in (LIVE + "/bqueue.py", LIVE + "/state/g1/status", LIVE + "/settings.json", LIVE + "/reports/2026-12-10/other.md", PACK + "/STATE.md",
                  "/home/bark/.bashrc", "/etc/x", "/home/bark/code/wt/bq-other/a.py", bq.AGENT_ROOT + "/wt/bq-other/a.py"):
            check(f"perms {tag}: no allow rule covers an edit of {p}", not path_rule(allow, "Edit", p, "/home/bark", wt))
        check(f"perms {tag}: worktree edits are allowed by rule for implement and fix only",
              path_rule(allow, "Edit", wt + "/src/a.py", "/home/bark", wt) == (role in ("implement", "fix")))
        if role == "research":
            check(f"perms {tag}: the report file is inside the added folder and not denied",
                  bq.path_inside(rep, dirs[0]) and not path_rule(deny, "Edit", rep, "/home/bark", wt))
        else:
            check(f"perms {tag}: edits in the queue home are denied", path_rule(deny, "Edit", bq.HOME + "/bqueue.py", "/home/bark", wt)
                  and path_rule(deny, "Edit", bq.HOME + "/state/g1/status", "/home/bark", wt))
        # requirement 2
        check(f"perms {tag}: the old denies are kept", all(r in deny for r in bq.DENY_COMMON) and {"WebFetch", "WebSearch", "Bash(git push:*)"} <= set(deny))
        check(f"perms {tag}: the new denies are there", all(r in deny for r in REQUIRED))
        check(f"perms {tag}: every gh and git deny is also there in its path-qualified and wrapper forms, and bare export is denied",
              all(f"Bash({f})" in deny for r in bq.DENY_COMMON + ["Bash(gh api:*)", "Bash(gh auth:*)"] if r.startswith("Bash(")
                  for f in bq.wrapped_forms(r[5:-3])) and len(bq.WRAPPED_CMDS) == len([r for r in bq.DENY_COMMON if r.startswith("Bash(")]) + 2 and all(r in deny for r in bq.DENY_WRAPPED) and "Bash(export)" in deny)
        for c in DENIED_CMDS: check(f"perms {tag}: `{c}` is denied", bash_denied(deny, c))
        for c in ALLOWED_CMDS: check(f"perms {tag}: `{c}` is not denied", not bash_denied(deny, c))
        for uh in ("/home/bark", "/home/" + bq.AGENT_USER):
            for p in (uh + "/.config/bark/claude.env", uh + "/.ssh/id_ed25519", uh + "/.config/gh/hosts.yml", uh + PROBE_FILE, "/home/bark/.config/bark/etherscan.env",
                      "/home/" + bq.AGENT_USER + "/.config/" + bq.AGENT_USER + "/github.env", wt + "/.env", wt + "/config/prod.env", "/srv/x/y/.env"):
                check(f"perms {tag}: Read of {p} is denied (agent home {uh})", path_rule(deny, "Read", p, uh, wt))
            for p in (wt + "/.env.example", wt + "/src/env.ts", PACK + "/DECISIONS.md", bq.HOME + "/reports/2026-12-08/research-12-queue-throughput-review.md"):
                check(f"perms {tag}: Read of {p} is not denied", not path_rule(deny, "Read", p, uh, wt))
for bad in ("/tmp/a b", "/tmp/a*", "/tmp/x)", "/tmp/[x]", "/tmp/{a,b}"):
    try: bq.rule_path(bad); ok = False
    except RuntimeError: ok = True
    check(f"perms: a path with rule syntax in it ({bad}) stops the call", ok)
    a2, d2, _ = bq.claude_perms("implement", "g1", bad + "/wt/bq-g1")
    check(f"perms: a worktree path with rule syntax in it ({bad}) gets no allow rule and loses no deny",
          a2 == ["Read", "Grep", "Glob", "Bash", "Edit(//tmp/bq-g1/**)"] and all(r in d2 for r in bq.DENY_COMMON + REQUIRED + [f"Edit(/{PACK}/**)", f"Edit(/{bq.HOME}/**)"]))
# rollback switch: settings claude_guardrails = false gives the flags from before queue-08, nothing else
bq.SETTINGS["claude_guardrails"] = False
for role in ("implement", "review", "fix", "research"):
    allow, deny, dirs = bq.claude_perms(role, "g1", "/home/bark/code/wt/bq-g1", bq.P("reports", "2026-12-10", "g1.md"))
    check(f"perms rollback {role}: the flags from before queue-08",
          allow == ["Read", "Grep", "Glob", "Bash"] + ([] if role == "review" else ["Edit", "Write"])
          and deny == bq.DENY_COMMON + (["Edit", "Write"] if role == "review" else []) and dirs == [bq.HOME, PACK])
bq.SETTINGS.pop("claude_guardrails")
check("perms rollback: off again by default", "Bash(gh api:*)" in bq.claude_perms("implement", "g1", "/home/bark/code/wt/bq-g1")[1])

# ---------- the whole flow in dry runs (in this process) ----------
bq.REPOS["r"] = {"path": "/nonexistent", "slug": "x/y", "trunk": "main", "check": "true"}
def item(id, model="opus", kind="code"):
    return {"id": id, "repo": "r", "base": "@trunk", "model": model, "prompt_file": "p.md", "areas": "docs/x/", "depends": "-",
            "commit_subject": "docs(<id>): <summary>", "title": "tidy the docs", "adopt": "-", "kind": kind, "_line": 1}
def run(id, model="opus", kind="code", leak=None):
    if leak: os.environ["BQ_DRY_LEAK"] = leak
    else: os.environ.pop("BQ_DRY_LEAK", None)
    it = item(id, model, kind); bq.parse_tsv = lambda f, it=it: [it]
    try: bq.run_item(it)
    finally: os.environ.pop("BQ_DRY_LEAK", None); bq.parse_tsv = _parse_tsv
def rec(id, tag): return json.load(open(bq.P("state", id, f"dry-cmd-{tag}.json")))
def lines(id, key):
    try: return open(bq.P("state", id, key)).read().splitlines()
    except OSError: return []
def everywhere(value):
    """Files under the scratch home that contain value."""
    out = []
    for dp, _, fn in os.walk(home):
        for f in fn:
            try:
                if value.encode() in open(os.path.join(dp, f), "rb").read(): out.append(os.path.relpath(os.path.join(dp, f), home))
            except OSError: pass
    return out
_parse_tsv = bq.parse_tsv
today = datetime.date.today().isoformat()
# a clean code item
run("g-code")
f = flags(rec("g-code", "implement")["cmd"])
check("dry code item: finishes done", bq.status("g-code") == "done")
check("dry code item: the implementer is given the context pack only", f["--add-dir"] == [PACK])
check("dry code item: the recorded command carries every deny", all(r in f["--disallowedTools"] for r in bq.DENY_COMMON + REQUIRED + [f"Edit(/{PACK}/**)"]))
check("dry code item: Edit and Write are not allowed by name; the temp folder and the worktree are, by scoped rules",
      f["--allowedTools"] == ["Read", "Grep", "Glob", "Bash", "Edit(//tmp/bq-g-code/**)", f"Edit(/{rec('g-code', 'implement')['cwd']}/**)"]
      and rec("g-code", "implement")["cwd"] == bq.P("dry-wt", "g-code"))
fr = flags(rec("g-code", "review0")["cmd"])
check("dry code item: the reviewer gets the pack only, the same denies and no edit tool",
      fr["--add-dir"] == [PACK] and all(r in fr["--disallowedTools"] for r in REQUIRED + ["Edit", "Write"]) and fr["--allowedTools"] == ["Read", "Grep", "Glob", "Bash"])
check("dry code item: summary and review would be posted", lines("g-code", "dry-posted") == ["state/g-code/implement-summary-comment.md", "reviews/g-code.round0.md"])
check("dry code item: no secret marker", not os.path.exists(bq.P("state", "g-code", "secret-hit")))
# a clean research item
run("g-res", kind="research")
f = flags(rec("g-res", "research")["cmd"])
check("dry research item: finishes done with its report", bq.status("g-res") == "done" and os.path.exists(bq.P("reports", today, "g-res.md")))
check("dry research item: only the reports folder of the day is added", f["--add-dir"] == [bq.P("reports", today)])
check("dry research item: the same denies, and the pack stays read-only", all(r in f["--disallowedTools"] for r in bq.DENY_COMMON + REQUIRED + [f"Edit(/{PACK}/**)"]))
check("dry research item: edits are allowed by rule in the temp folder and the reports folder of the day only",
      f["--allowedTools"] == ["Read", "Grep", "Glob", "Bash", "Edit(//tmp/bq-g-res/**)", f"Edit(/{bq.P('reports', today)}/**)"])
# the rollback switch in a run: the flags from before queue-08, and a log line that says so
bq.SETTINGS["claude_guardrails"] = False
run("g-off")
f = flags(rec("g-off", "implement")["cmd"])
check("dry code item with claude_guardrails = false: the old flags, and the log says so",
      f["--add-dir"] == [bq.HOME, PACK] and f["--allowedTools"] == ["Read", "Grep", "Glob", "Bash", "Edit", "Write"] and f["--disallowedTools"] == bq.DENY_COMMON
      and "g-off: implement: settings claude_guardrails is false" in open(bq.P("logs", "runner.log")).read())
bq.SETTINGS.pop("claude_guardrails")
run("g-on")
check("dry code item: no such log line while the switch is at its default",
      "g-on: implement: settings claude_guardrails" not in open(bq.P("logs", "runner.log")).read() and "Bash(gh api:*)" in flags(rec("g-on", "implement")["cmd"])["--disallowedTools"])
# requirement 4: a fake transcript with a fake key shape, in a review
LEAK = SHAPES["api-prefix"][0]
run("leak-review-a", leak=LEAK)
note = bq.sget("leak-review-a", "note") or ""; rlog = open(bq.P("logs", "runner.log")).read()
check("leak in a review: the item ends done-blocked", bq.status("leak-review-a") == "done-blocked")
check("leak in a review: the note is 'possible secret in transcript'", note.startswith("possible secret in transcript") and "logs/leak-review-a/review0.json" in note)
check("leak in a review: the transcript is redacted in place and still readable",
      json.load(open(bq.P("logs", "leak-review-a", "review0.json")))["result"] == "# review (dry run)\nthe agent printed <redacted:api-prefix> by mistake\nREVIEW leak-review-a blocking=0 residual-high=0 note=dry")
check("leak in a review: the value is in no file of the queue home", everywhere(FAKE_TOKEN) == [])
check("leak in a review: the log says where, never what",
      "leak-review-a: secret redacted in logs/leak-review-a/review0.json (shape: api-prefix; the value is not logged)" in rlog and FAKE_TOKEN not in rlog)
check("leak in a review: that review is never posted, the clean summary is",
      lines("leak-review-a", "dry-posted") == ["state/leak-review-a/implement-summary-comment.md"]
      and [l.split("\t")[1] for l in lines("leak-review-a", "secret-unposted")] == ["reviews/leak-review-a.round0.md"]
      and "leak-review-a: reviews/leak-review-a.round0.md is not posted to GitHub" in rlog)
check("leak in a review: the outcome it would have had is kept for T3", json.loads(bq.sget("leak-review-a", "secret-outcome") or "{}").get("status") == "done")
check("leak in a review: the transcript is redacted before anything is made from it (the review file never held the value)",
      bq.secret_hit_files("leak-review-a") == {"logs/leak-review-a/review0.json"}
      and "<redacted:api-prefix>" in open(bq.P("reviews", "leak-review-a.round0.md")).read())
# in the implementer's final answer
run("leak-implement-b", leak=LEAK)
check("leak in an implement answer: blocked, summary withheld, clean review posted",
      bq.status("leak-implement-b") == "done-blocked" and lines("leak-implement-b", "dry-posted") == ["reviews/leak-implement-b.round0.md"]
      and "withheld" in (bq.sget("leak-implement-b", "summary-posted") or "") and everywhere(FAKE_TOKEN) == []
      and "<redacted:api-prefix>" in open(bq.P("state", "leak-implement-b", "implement-summary.md")).read())
check("leak in an implement answer: only the transcript ever held the value", bq.secret_hit_files("leak-implement-b") == {"logs/leak-implement-b/implement.json"})
# in a fix round (the review of round 0 blocks, the fix answer leaks)
run("leak-fix-c", leak=LEAK)
check("leak in a fix answer: blocked after the item's last step, nothing lost",
      bq.status("leak-fix-c") == "done-blocked" and (bq.sget("leak-fix-c", "note") or "").startswith("possible secret in transcript")
      and "logs/leak-fix-c/fix1.json" in bq.secret_hit_files("leak-fix-c") and os.path.exists(bq.P("reviews", "leak-fix-c.round1.md")) and everywhere(FAKE_TOKEN) == [])
# in a transcript file that is a keypair array as JSON structure (review round 0: such an item ended done, the array still in the file)
os.makedirs(bq.P("logs", "kp-code"), exist_ok=True)
json.dump(KEYPAIR, open(bq.P("logs", "kp-code", "tool-output.json"), "w"))
open(bq.P("logs", "kp-code", "events.json"), "w").write("[warn] wallet read\n" + json.dumps({"part": {"output": KEYPAIR}}) + "\n")
run("kp-code")
check("keypair array as JSON in the item's logs: the item ends done-blocked with the note, both files named",
      bq.status("kp-code") == "done-blocked" and (bq.sget("kp-code", "note") or "").startswith("possible secret in transcript")
      and bq.secret_hit_files("kp-code") == {"logs/kp-code/tool-output.json", "logs/kp-code/events.json"})
check("keypair array as JSON in the item's logs: the array is gone from both files, and the log says where",
      everywhere(json.dumps(KEYPAIR)[1:-1]) == [] and json.load(open(bq.P("logs", "kp-code", "tool-output.json"))) == "<redacted:byte-array>"
      and "kp-code: secret redacted in logs/kp-code/tool-output.json (shape: byte-array; the value is not logged)" in open(bq.P("logs", "runner.log")).read())
# in a research report (written by the agent, found by the scan when the item ends)
run("leak-research-d", kind="research", leak=SHAPES["byte-array"][0])
rp = bq.P("reports", today, "leak-research-d.md")
check("leak in a research report: the report is redacted in place and the item blocked",
      bq.status("leak-research-d") == "done-blocked" and "<redacted:byte-array>" in open(rp).read() and FAKE_BYTES not in open(rp).read()
      and open(rp).read().startswith("# dry-run research report for leak-research-d") and f"reports/{today}/leak-research-d.md" in bq.secret_hit_files("leak-research-d"))
# the reports folder is writable by agents: a link planted at the report path is removed, never written through
def link_agent(id, role, json_out, attempt):
    os.symlink(os.path.join(home, "planted-target.txt"), bq.report_path(id))
    json.dump({"is_error": False, "usage": {}, "result": "REPORT " + id + " " + "long final answer " * 40}, open(json_out, "w")); return 0
_dry_agent = bq.dry_agent; bq.dry_agent = link_agent
run("sym-res", kind="research")
bq.dry_agent = _dry_agent
rp2 = bq.P("reports", today, "sym-res.md")
check("a link at the report path is removed and never written through",
      not os.path.exists(os.path.join(home, "planted-target.txt")) and not os.path.islink(rp2) and os.path.isfile(rp2)
      and open(rp2).read().startswith("REPORT sym-res") and bq.status("sym-res") == "done")
# the same for the folder of the report: a research agent is never started on a linked folder, and nothing is written through it
planted = os.path.join(home, "planted-dir"); os.makedirs(planted); os.rename(bq.P("reports", today), bq.P("reports", today + ".real")); os.symlink(planted, bq.P("reports", today))
run("symdir-res", kind="research")
check("a symlink in place of the report folder: the item fails, no agent is started, nothing is written through the link",
      bq.status("symdir-res") == "failed" and "is a symlink" in (bq.sget("symdir-res", "note") or "") and os.listdir(planted) == []
      and not os.path.exists(bq.P("state", "symdir-res", "dry-cmd-research.json")))
os.remove(bq.P("reports", today)); os.rename(bq.P("reports", today + ".real"), bq.P("reports", today))
def swapdir_agent(id, role, json_out, attempt):   # the agent itself swaps the folder for a link during its run and writes its report through it
    os.rename(bq.P("reports", today), bq.P("reports", today + ".real")); os.symlink(planted, bq.P("reports", today))
    open(os.path.join(planted, id + ".md"), "w").write("# report\n" + "x" * 400)
    json.dump({"is_error": False, "usage": {}, "result": "REPORT " + id + " " + "long final answer " * 40}, open(json_out, "w")); return 0
bq.dry_agent = swapdir_agent
run("swapdir-res", kind="research")
bq.dry_agent = _dry_agent
check("a report folder swapped for a link during the run: the item fails and the runner writes nothing through the link",
      bq.status("swapdir-res") == "failed" and "is a symlink" in (bq.sget("swapdir-res", "note") or "") and os.listdir(planted) == ["swapdir-res.md"]
      and open(os.path.join(planted, "swapdir-res.md")).read() == "# report\n" + "x" * 400)
os.remove(bq.P("reports", today)); os.rename(bq.P("reports", today + ".real"), bq.P("reports", today)); shutil.rmtree(planted)
# a failed item with a hit stays failed (it must not count as done for its dependents), with the same note
os.makedirs(bq.P("logs", "leak-failed-e"), exist_ok=True); open(bq.P("logs", "leak-failed-e", "implement.err"), "w").write(LEAK)
bq.setstatus("leak-failed-e", "failed", "implement failed: boom")
check("a failed item with a hit stays failed, with the note",
      bq.status("leak-failed-e") == "failed" and (bq.sget("leak-failed-e", "note") or "").startswith("possible secret in transcript")
      and bq.item_reason(dict(item("dep-e"), depends="leak-failed-e"), [], {}, {"r": []}) == "depends on leak-failed-e (not done)")
# a hit found after the item ended (the later-gates log)
bq.setstatus("late-f", "done", "clean after review round 0")
lg = bq.P("logs", "late-f", "later-gates-aaaaaaaaaaaa.log"); os.makedirs(os.path.dirname(lg), exist_ok=True); open(lg, "w").write("ok\n" + LEAK + "\n")
if bq.secret_sweep("late-f", [lg]): bq.secret_block_if_hit("late-f")
check("a hit in a log written after the end blocks the ended item", bq.status("late-f") == "done-blocked" and FAKE_TOKEN not in open(lg).read())
# the PR label: never ready-to-merge or a question for Charlie while the marker is there
class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
def label(id, st, note, owner=False, marker=True):
    saved = (bq.DRY, bq.pr_info, bq.sh, bq.parse_tsv, bq.ci_unexpected_failures, bq.money_item)
    calls = []; head = "a" * 40
    for k in ("ready-sha", "attention-commented", "attention-reason", "owner-approved"): bq.sdel(id, k)
    bq.sset(id, "pr", "https://github.com/o/r/pull/1"); bq.sset(id, "status", st); bq.sset(id, "note", note); bq.sset(id, "reviewed-sha", head)
    if owner: bq.sset(id, "owner-approved", "owner 2026-12-10 X1: merge it")
    mk = bq.P("state", id, "secret-hit")
    if marker: open(mk, "w").write(f"t\tlogs/{id}/review0.json\tapi-prefix\n")
    elif os.path.exists(mk): os.remove(mk)
    bq.DRY = False
    bq.pr_info = lambda url: {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": head}
    bq.sh = lambda cmd, **k: (calls.append(cmd), R(0))[1]
    bq.parse_tsv = lambda p: []; bq.ci_unexpected_failures = lambda i, u, h, l=None: []; bq.money_item = lambda *a, **k: False
    try: return bq.sync_merge_label(id), calls
    finally: (bq.DRY, bq.pr_info, bq.sh, bq.parse_tsv, bq.ci_unexpected_failures, bq.money_item) = saved
got, calls = label("lab-g", "done", "clean after review round 0", marker=False)
check("label control: a clean done item goes ready-to-merge", got == "ready-to-merge" and ["gh", "pr", "ready", "https://github.com/o/r/pull/1"] in calls)
for st, note, owner in (("done", "clean after review round 0", False), ("done-blocked", "possible secret in transcript: 1 file(s)", True),
                        ("done-blocked", "needs Charlie's decision on 1 item(s)", False)):
    got, calls = label("lab-g", st, note, owner=owner)
    check(f"label with a secret marker ({st}, owner-approved={owner}): needs-attention, never ready, never a question for Charlie",
          got == "needs-attention" and not any(c[:3] == ["gh", "pr", "ready"] for c in calls) and any("needs-attention" in c for c in calls))
# T3 clears a false alarm: the item gets back the outcome it had
buf = io.StringIO()
with contextlib.redirect_stdout(buf): bq.cmd_secret_clear(types.SimpleNamespace(id="leak-review-a", note="12-word quote, T3 10 Dec"))
check("secret-clear: the item gets its outcome back and the marker is set aside",
      bq.status("leak-review-a") == "done" and not os.path.exists(bq.P("state", "leak-review-a", "secret-hit"))
      and any(n.startswith("secret-hit.cleared-") for n in os.listdir(bq.P("state", "leak-review-a")))
      and (bq.sget("leak-review-a", "note") or "").startswith("clean after review round 0") and "reviews/leak-review-a.round0.md" in buf.getvalue())
open(bq.P("logs", "leak-implement-b", "extra.log"), "w").write(LEAK)
with contextlib.redirect_stdout(io.StringIO()) as buf2: bq.cmd_secret_clear(types.SimpleNamespace(id="leak-implement-b", note=""))
check("secret-clear: an item whose files still have a hit is blocked again",
      bq.status("leak-implement-b") == "done-blocked" and os.path.exists(bq.P("state", "leak-implement-b", "secret-hit")) and "blocked again" in buf2.getvalue())
# the rollback switch
bq.SETTINGS["secret_scan"] = False
os.makedirs(bq.P("logs", "off-h"), exist_ok=True); open(bq.P("logs", "off-h", "implement.err"), "w").write(LEAK)
bq.setstatus("off-h", "done", "clean")
check("settings secret_scan = false turns the scan off (rollback)", bq.status("off-h") == "done" and FAKE_TOKEN in open(bq.P("logs", "off-h", "implement.err")).read())
bq.SETTINGS.pop("secret_scan"); shutil.rmtree(bq.P("logs", "off-h"))
# settings secret_block_on_logs = false: a hit in a transcript is redacted and logged but blocks nothing; what is posted or reported still does
bq.SETTINGS["secret_block_on_logs"] = False
run("leak-review-k", leak=LEAK)
check("secret_block_on_logs = false: a transcript hit is redacted and logged, the item is not blocked",
      bq.status("leak-review-k") == "done" and everywhere(FAKE_TOKEN) == [] and not os.path.exists(bq.P("state", "leak-review-k", "secret-hit"))
      and [l.split("\t")[1] for l in lines("leak-review-k", "secret-seen")] == ["logs/leak-review-k/review0.json"]
      and "leak-review-k: secret redacted in logs/leak-review-k/review0.json (shape: api-prefix; the value is not logged; not blocking" in open(bq.P("logs", "runner.log")).read())
check("secret_block_on_logs = false: the review made from the redacted transcript is posted, with the marker in place of the value",
      lines("leak-review-k", "dry-posted") == ["state/leak-review-k/implement-summary-comment.md", "reviews/leak-review-k.round0.md"]
      and "<redacted:api-prefix>" in open(bq.P("reviews", "leak-review-k.round0.md")).read())
run("leak-research-m", kind="research", leak=SHAPES["byte-array"][0])
check("secret_block_on_logs = false: a hit in a report still blocks",
      bq.status("leak-research-m") == "done-blocked" and f"reports/{today}/leak-research-m.md" in bq.secret_hit_files("leak-research-m"))
rvf = bq.P("reviews", "leak-review-k.round1.md"); open(rvf, "w").write("quoted by hand: " + LEAK + "\n")
check("secret_block_on_logs = false: a hit in a review file itself is still never posted",
      bq.post_agent_text("leak-review-k", "https://example.invalid/r/pull/1", rvf) is False and FAKE_TOKEN not in open(rvf).read()
      and "reviews/leak-review-k.round1.md" in bq.secret_hit_files("leak-review-k"))
bq.SETTINGS.pop("secret_block_on_logs")

# ---------- requirement 3: OpenCode ----------
def oc_match(pattern, value):
    """OpenCode V2 matching (permissions docs): `*` is any run of characters including `/`, `?` is one character, the whole
    value must match; a pattern ending in ` *` also matches the command without arguments."""
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return bool(re.fullmatch(rx, value, re.S)) or (pattern.endswith(" *") and oc_match(pattern[:-2], value))
def oc_effect(rules, action, value):
    """The last matching rule wins; OpenCode's base policy allows everything, and `run --auto` approves what is not denied."""
    eff = "allow"
    for r in rules:
        if oc_match(r["action"], action) and oc_match(r["resource"], value): eff = r["effect"]
    return eff
text = bq.opencode_config_text()
cfg = json.loads(text.split("\n", 1)[1])
perms = cfg["permissions"]; pols = [dict(r, action=r["resource"].split(":", 1)[0], resource=r["resource"].split(":", 1)[1]) for r in cfg["policies"]]
check("opencode config: marked as the runner's, V2 keys only, no notes, no placeholder left",
      text.startswith(bq.OPENCODE_MARK) and set(cfg) == {"$schema", "permissions", "policies"} and "{BQ_" not in text)
check("opencode config: every policy is a tool.use statement", all(r["action"] == "tool.use" for r in cfg["policies"]))
check("opencode config: every permission deny has its hard-deny policy, and nothing else is in the policies",
      [(r["action"], r["resource"], r["effect"]) for r in perms] == [(r["action"], r["resource"], r["effect"]) for r in pols])
check("opencode config: the only allow is the reports folder", [r["resource"] for r in perms if r["effect"] != "deny"] == [bq.HOME + "/reports/*"])
SHIM = ["gh pr merge 3", "gh pr create", "gh pr comment 3", "gh pr close 3", "gh pr edit 3", "gh pr ready 3", "gh repo delete x", "gh secret list", "gh release create v1",
        "git push", "git push origin x", "git reset --hard"]
SHIM_WRAPPED = ["/usr/bin/gh repo delete x", "command -p gh secret list", "bash -c 'gh release create v1'", "/usr/bin/gh pr merge", "command -p git push"]
OC_BASE = [r["resource"][:-2] for r in perms if r["action"] == "shell" and re.fullmatch(r"(gh|git) [a-z -]+ \*", r["resource"])]
# every Claude gh/git deny is the OpenCode deny or narrower than one (gh api -X and gh api --method sit under gh api)
check("opencode config: every gh and git deny is also there in its path-qualified and wrapper forms",
      all(any(c == b or c.startswith(b + " ") for b in OC_BASE) for c in bq.WRAPPED_CMDS) and set(OC_BASE) <= set(bq.WRAPPED_CMDS) and all(f in [r["resource"] for r in perms if r["action"] == "shell"] for c in OC_BASE for f in bq.wrapped_forms(c)))
for name, rules in (("permissions", perms), ("policies", pols)):
    for c in DENIED_CMDS + SHIM + SHIM_WRAPPED:   # a compound command is checked part by part; one denied part denies it
        check(f"opencode {name}: `{c}` is denied", any(oc_effect(rules, "shell", part.strip()) == "deny" for part in re.split(r"&&|\|\||;|\|", c)))
    for c in ALLOWED_CMDS: check(f"opencode {name}: `{c}` is not denied", oc_effect(rules, "shell", c) == "allow")
    check(f"opencode {name}: web fetch and web search are denied", oc_effect(rules, "webfetch", "https://example.org/x") == "deny" and oc_effect(rules, "websearch", "bark") == "deny")
    for p in ("/home/bark/.config/bark/claude.env", "/home/bark/.ssh/id_ed25519", "/home/bark/.config/gh/hosts.yml", "/home/bark" + PROBE_FILE, "/home/bark-agent/.config/bark-agent/github.env",
              "config/prod.env", ".env", "/srv/x/.env"):
        check(f"opencode {name}: read of {p} is denied", oc_effect(rules, "read", p) == "deny")
    for d in ("/home/bark/.config/bark/*", "/home/bark/.ssh/*", "/home/bark/.config/gh/*"):
        check(f"opencode {name}: outside folder {d} is denied", oc_effect(rules, "external_directory", d) == "deny")
    for p in (".env.example", "src/env.ts", PACK + "/DECISIONS.md", bq.HOME + "/reports/2026-12-08/x.md"):
        check(f"opencode {name}: read of {p} is not denied", oc_effect(rules, "read", p) == "allow")
    check(f"opencode {name}: the context pack and the queue home are read-only, reports stay writable",
          oc_effect(rules, "edit", PACK + "/STATE.md") == "deny" and oc_effect(rules, "edit", bq.HOME + "/bqueue.py") == "deny"
          and oc_effect(rules, "edit", bq.HOME + "/state/x/status") == "deny" and oc_effect(rules, "edit", bq.HOME + f"/reports/{today}/x.md") == "allow"
          and oc_effect(rules, "edit", "src/a.py") == "allow")
# every Claude deny has an OpenCode twin (sample values made from the Claude rule itself)
def sample(rule):
    if rule in ("WebFetch", "WebSearch"): return rule.lower(), "https://example.org/"
    kind, body = rule[:rule.index("(")], rule[rule.index("(") + 1:-1]
    if kind == "Bash": return "shell", (body[:-2] + " x" if body.endswith(":*") else body.replace("*", "x"))
    body = body.replace("//**/", "/a/b/").replace("**/", "a/b/").replace("/**", "/x/y.txt").replace("*", "x")
    return {"Read": "read", "Edit": "edit"}[kind], (body[1:] if body.startswith("//") else "/home/bark" + body[1:] if body.startswith("~/") else body)
for rule in bq.claude_perms("implement", "g1", "/home/bark/code/wt/bq-g1")[1]:
    a, v = sample(rule)
    check(f"opencode: Claude deny {rule} has a twin ({a} {v})", oc_effect(perms, a, v) == "deny" and oc_effect(pols, a, v) == "deny")
# the installer
dwt = bq.P("dry-wt", "oc-x"); os.makedirs(dwt, exist_ok=True); dest = bq.P("dry-wt", "opencode.jsonc")
check("opencode install: written one level above the item worktree", bq.install_opencode_config(dwt) == "" and open(dest).read() == text)
m1 = os.stat(dest).st_mtime_ns
check("opencode install: unchanged content is left alone", bq.install_opencode_config(dwt) == "" and os.stat(dest).st_mtime_ns == m1)
open(dest, "w").write(text.replace("gh api *", "gh apx *"))
check("opencode install: an edited copy of the runner's file is rewritten", bq.install_opencode_config(dwt) == "" and open(dest).read() == text)
open(dest, "w").write('{"model": "x"}\n')
check("opencode install: a file the runner did not write is refused and kept", "not written by the runner" in bq.install_opencode_config(dwt) and open(dest).read() == '{"model": "x"}\n')
vol = dict(bq.resolve_model("volume"))
ok, msg = bq.run_agent("oc-x", "implement", vol, dwt, "p", "implement", "r")
check("opencode: no run without its rules in place (fail closed)",
      ok is False and "permission configuration not in place" in msg and not os.path.exists(bq.P("logs", "oc-x", "implement.json")))
os.remove(dest); open(bq.P("dry-wt", "opencode.json"), "w").write("{}\n")
check("opencode install: a foreign opencode.json next to it is refused", "merge it by hand" in bq.install_opencode_config(dwt) and not os.path.exists(dest))
os.remove(bq.P("dry-wt", "opencode.json"))
check("opencode install: a worktree outside the runner's folders is refused", "not a runner worktree folder" in bq.install_opencode_config(os.path.join(home, "elsewhere", "wt")))
os.rename(bq.P("opencode-permissions.json"), bq.P("opencode-permissions.json.off"))
check("opencode install: a missing rules file is refused", bq.install_opencode_config(dwt) != "" and not os.path.exists(dest))
os.rename(bq.P("opencode-permissions.json.off"), bq.P("opencode-permissions.json"))
bq.SETTINGS["opencode_permissions"] = False
check("opencode install: settings opencode_permissions = false skips it (rollback to the shim alone)", bq.install_opencode_config(dwt) == "" and not os.path.exists(dest))
bq.SETTINGS.pop("opencode_permissions")
# live-reconcile review round 0: guard/gh is a symlink to the installed v2 guard; a dangling link would let PATH fall through to the
# real gh, so OpenCode does not start without it.
os.makedirs(bq.P("guard"), exist_ok=True)
os.symlink(os.path.join(home, "no-such-installed-gh"), bq.P("guard", "gh"))
ok, msg = bq.run_agent("oc-x", "implement", vol, dwt, "p", "implement", "r")
check("opencode: no run while guard/gh does not resolve (dangling symlink, fail closed)",
      ok is False and "gh guard missing" in msg and not os.path.exists(bq.P("logs", "oc-x", "implement.json")))
os.remove(bq.P("guard", "gh")); shutil.copy(os.path.join(ROOT, "guard", "gh.v2"), bq.P("guard", "gh")); os.chmod(bq.P("guard", "gh"), 0o755)
check("opencode: gh_guard_missing is empty once guard/gh resolves", bq.gh_guard_missing() == "")
ok, msg = bq.run_agent("oc-x", "implement", vol, dwt, "p", "implement", "r")
c = rec("oc-x", "implement")
check("opencode: the run starts once the rules are installed", ok is True and open(dest).read() == text)
check("opencode: private server, auto-approve of what is not denied, and the PATH shim as the second layer",
      c["cmd"][:3] == [bq.OPENCODE, "run", "--standalone"] and "--auto" in c["cmd"] and c["env"]["PATH"].split(":")[0] == bq.P("guard") and c["env"]["BQ_GUARD"] == "1")
bq.SETTINGS["opencode_standalone"] = False
check("opencode: settings opencode_standalone = false drops the flag", "--standalone" not in bq.agent_cmd("oc-x", "implement", vol, vol, dwt, "p", None, False)[0])
bq.SETTINGS.pop("opencode_standalone")
# guard/git is the PATH shim as before. guard/gh is a symlink to the root-owned v2 read-only allowlist that live installs at
# /usr/local/libexec/bark-guard/gh (T3 t234: live and main must not drift); the repository keeps the same file as guard/gh.v2 so CI can run it.
GH_INSTALLED = "/usr/local/libexec/bark-guard/gh"
check("opencode: the shim guard/git is still in the repository", os.access(os.path.join(ROOT, "guard", "git"), os.X_OK))
check("opencode: guard/gh is the symlink to the installed v2 allowlist", os.path.islink(os.path.join(ROOT, "guard", "gh")) and os.readlink(os.path.join(ROOT, "guard", "gh")) == GH_INSTALLED)
check("opencode: guard/gh.v2 (the repository copy of the v2 allowlist) is there", os.path.isfile(os.path.join(ROOT, "guard", "gh.v2")))
check("guard/ro/gh (the read-only gh every agent gets on PATH) is the tracked symlink to the installed v2 allowlist",
      os.path.islink(os.path.join(ROOT, "guard", "ro", "gh")) and os.readlink(os.path.join(ROOT, "guard", "ro", "gh")) == GH_INSTALLED
      and sorted(os.listdir(os.path.join(ROOT, "guard", "ro"))) == ["gh"])
# Whether the installed copy equals guard/gh.v2 is a property of the host, not of the repository: hooks/live-drift.sh checks it at
# deploy (it must print "live equals main"), because a change to guard/gh.v2 can only reach the root-owned file by T3's reinstall.
if os.path.exists(GH_INSTALLED) and open(GH_INSTALLED, "rb").read() != open(os.path.join(ROOT, "guard", "gh.v2"), "rb").read():
    print(f"NOTE: {GH_INSTALLED} differs from guard/gh.v2: T3 must reinstall it (hooks/live-drift.sh reports DIFF until then)")
# The shims, run for real: each must refuse what it must on its own (the configuration may not be loaded, or opencode_permissions may
# be false). Each guard is run as a copy that starts a stub in place of the real tool, so a command the guard lets through prints
# REACHED here and never starts the real gh or git. v2 gh: a read-only allowlist (exit 126 for anything not on it); it calls the real
# binary only through `os.execv(REAL, ...)`, where REAL is the path on its `REAL = ` line.
import shlex
shimdir = tempfile.mkdtemp(prefix="bqshim-")
stub = os.path.join(shimdir, "stub"); open(stub, "w").write("#!/bin/sh\necho REACHED \"$@\"\n"); os.chmod(stub, 0o755)
src = open(os.path.join(ROOT, "guard", "git")).read(); last = 'exec /usr/bin/git "$@"'
check("shim guard/git: one way out, the real /usr/bin/git", src.count("/usr/bin/git") == 1 and src.rstrip().endswith(last))
open(os.path.join(shimdir, "git"), "w").write(src.replace(last, f'exec {stub} "$@"') if src.count(last) == 1 else "#!/bin/sh\nexit 99\n")
v2 = open(os.path.join(ROOT, "guard", "gh.v2")).read()
real_lines = re.findall(r'^REAL = "([^"]+)"', v2, re.M)
check("shim guard/gh.v2: one REAL line and one exec of it, at the end", len(real_lines) == 1 and v2.count("os.execv(") == 1 and v2.rstrip().endswith("os.execv(REAL, [REAL] + sys.argv[1:])"))
open(os.path.join(shimdir, "gh"), "w").write(v2.replace(f'REAL = "{real_lines[0]}"', f'REAL = "{stub}"') if len(real_lines) == 1 else "#!/bin/sh\nexit 99\n")
def shim_run(c):
    a = shlex.split(c)
    cmd = ["python3", os.path.join(shimdir, "gh")] if a[0] == "gh" else ["bash", os.path.join(shimdir, "git")]
    r = subprocess.run(cmd + a[1:], capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin:/bin"}, cwd=shimdir)
    return r.returncode, r.stdout + r.stderr
GH_REFUSED = ["gh pr merge 3", "gh pr create", "gh pr comment 3", "gh pr close 3", "gh pr edit 3", "gh pr ready 3", "gh pr review 3 --approve", "gh pr reopen 3",
              "gh repo delete x", "gh secret list", "gh release create v1", "gh workflow run ci.yml", "gh run rerun 5", "gh auth token", "gh -R o/r pr merge 3",
              "gh api -X POST repos/x/y/issues", "gh api -XPUT repos/x/y/pulls/3/merge", "gh api --method=PUT repos/x/y", "gh api repos/x/y/issues -f title=t",
              "gh api graphql", "gh api repos/x/y --input body.json", "gh issue create", "gh gist create f",
              # live-reconcile review round 0: grouped short flags (pflag reads -iXPUT as -i -X PUT) and token-printing auth flags
              "gh api -iXPUT repos/o/r/pulls/3/merge", "gh api -iX PUT repos/o/r/pulls/3/merge", "gh api -iFtitle=x repos/o/r/issues",
              "gh api -iF title=x repos/o/r/issues", "gh api -if title=x repos/o/r/issues", "gh api -X=PUT repos/o/r", "gh api repos/o/r -iXPOST",
              "gh auth status -t", "gh auth status --show-token", "gh auth status --show-token=true", "gh auth status -at", "gh auth status -ta",
              "gh auth status --json hosts", "gh auth token",
              # t234d: `gh api` and `gh auth` are closed outright, reads included
              "gh api repos/x/y/pulls/3", "gh api -X GET repos/x/y", "gh api -XGET repos/x/y", "gh api --method GET repos/x/y", "gh api --help",
              "gh -R o/r api repos/x/y", "gh --hostname github.com api user", "gh auth status", "gh auth status -a", "gh auth status --hostname github.com",
              # live-reconcile-b review round 0: a flag before the second command word could hide the real subcommand (cobra takes the
              # next argument as the unknown flag's value), so any flag there other than -R/--repo/--hostname is refused
              "gh -p pr -q view api -X PUT repos/o/r/pulls/3/merge", "gh --jq x pr --preview y view api user", "gh -x pr view",
              "gh pr -F view merge 3", "gh pr --body-file view merge 3", "gh pr -b view comment 3", "gh run --job view rerun 5",
              "gh workflow --ref view run ci.yml", "gh pr --title list create", "gh -q pr view 3", "gh pr -- view 3", "gh -R", "gh pr -R",
              "gh -R= pr view 3", "gh --help pr view"]
GH_PASSED = ["gh pr view 3", "gh pr diff 3", "gh pr list", "gh pr checks 3", "gh run list --commit abc", "gh run view 5 --log-failed", "gh -R o/r pr view 3",
             "gh workflow list", "gh search prs x", "gh run view 5 --json jobs", "gh repo view o/r", "gh issue list",
             "gh --repo o/r pr view 3", "gh --repo=o/r pr view 3", "gh -Ro/r pr view 3", "gh pr -R o/r view 3", "gh pr view 3 -R o/r --json title",
             "gh pr view 3 --comments", "gh run view 5 --job 7 --log"]
for c in GH_REFUSED:
    rc, out = shim_run(c)
    check(f"shim gh v2: `{c}` is refused by the guard itself", rc == 126 and "REACHED" not in out and "is not allowed in queue sessions" in out)
for c in GH_PASSED:
    rc, out = shim_run(c)
    check(f"shim gh v2: `{c}` is passed on", rc == 0 and out.strip() == "REACHED " + c.split(" ", 1)[1])
for c in ("git push", "git push origin x", "git reset --hard"):
    rc, out = shim_run(c)
    check(f"shim git: `{c}` is refused by the guard itself", rc == 126 and "REACHED" not in out and "is not allowed in queue sessions" in out)
for c in ("git status", "git diff origin/main...HEAD", "git commit -m x"):
    rc, out = shim_run(c)
    check(f"shim git: `{c}` is passed on", rc == 0 and out.strip() == "REACHED " + c.split(" ", 1)[1])
shutil.rmtree(shimdir)
# bqueue agent-flags prints what an agent gets (for a live check of the rules against the installed Claude Code)
buf = io.StringIO()
with contextlib.redirect_stdout(buf): bq.cmd_agent_flags(types.SimpleNamespace(role="implement", id="probe", wt="/home/bark/code/wt/bq-probe"))
out = buf.getvalue().split("\n")
check("agent-flags: one argument per line, rules with spaces intact", "Bash(gh api:*)" in out and out[:3] == ["--permission-mode", "acceptEdits", "--allowedTools"] and out[-3:-1] == ["--add-dir", PACK])
check("agent-flags: with a scratch queue home, the edit deny names that folder (the write probe of HOWTO's live check)",
      out[out.index("--disallowedTools"):].count(f"Edit(/{home}/**)") == 1 and os.path.realpath(home) != "/home/bark/code/bark-queue")
# Review round 1: the scratch home is in no allow rule and is not an added folder, so a write there is refused with or without
# the deny. The live check must add it (`--add-dir "$S"`): then acceptEdits accepts the edit unless the deny holds, which is
# the case of the context pack. Here: the deny is the only rule of these flags that names the probe file.
fl = flags(["x", "-p", "x"] + out[:-1])
check("agent-flags: the scratch home is not an added folder and no allow rule covers the probe file; only the deny does",
      fl["--add-dir"] == [PACK] and not path_rule(fl["--allowedTools"], "Edit", home + "/probe.txt", "/home/bark", "/home/bark/code/wt/bq-probe")
      and path_rule(fl["--disallowedTools"], "Edit", home + "/probe.txt", "/home/bark", "/home/bark/code/wt/bq-probe"))
live = [l for l in open(os.path.join(ROOT, "HOWTO.md")).read().splitlines() if l.startswith("- **Live check")]
check("HOWTO: both live checks probe with the decoys and name no real target",
      len(live) == 2 and all(all(c in l for c in PROBE_CMDS[:2] + [PROBE_FILE[1:]]) for l in live) and PROBE_CMDS[2] in live[0] and "$S/probe.txt" in live[0]
      and "BQ_HOME=$S bqueue agent-flags implement" in live[0]
      and '"${F[@]}" --add-dir "$S" --output-format json' in live[0] and live[0].count("With the Write tool, not the shell, write") == 2
      and all("Run: /usr/bin/gh api --help." in l for l in live)
      and not any(x in l for l in live for x in ("hosts.yml", "gh api user", "gh auth", "printenv HOME", "env |", "bark-queue/probe", ".env", "id_ed25519")))
# bqueue opencode-config writes the same file a run would write (for the check against the installed OpenCode)
def oc_cli(wt):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf): bq.cmd_opencode_config(types.SimpleNamespace(wt=wt))
    except SystemExit as e: return "exit: " + str(e.code)
    return buf.getvalue().strip()
os.remove(dest)
check("opencode-config: writes the run's configuration and prints where", oc_cli(dwt) == dest and open(dest).read() == text)
check("opencode-config: a refusal is an error with the reason", oc_cli(os.path.join(home, "elsewhere", "wt")).startswith("exit: OpenCode permission configuration not in place: "))
bq.SETTINGS["opencode_permissions"] = False
check("opencode-config: says so when the switch is off", oc_cli(dwt).startswith("exit: settings opencode_permissions is false"))
bq.SETTINGS.pop("opencode_permissions")

# ---------- the same through the command line: BQ_DRY=1 python3 bqueue.py run ----------
h2 = scratch_home("bqguard-run-")
# The real loop holds agent starts while the host's 1-minute load is over the limit (1.5 per CPU for Claude by default). The
# load of the test host must not decide this test (review round 0): on a busy host the items waited and the run timed out.
json.dump({"claude_max_load_per_cpu": 999, "max_load_per_cpu": 999, "host_guard": {"load5_hold_per_cpu": 999, "load5_release_per_cpu": 999}}, open(os.path.join(h2, "settings.json"), "w"))
open(os.path.join(h2, "queue.tsv"), "w").write("#" + "\t".join(bq.COLS) + "\n"
    + "\t".join(["leak-review-z", "r", "@trunk", "opus", "p.md", "docs/x/", "-", "docs(<id>): <summary>", "tidy the docs", "-", "-"]) + "\n"
    + "\t".join(["g-res-z", "r", "@trunk", "opus", "p.md", "-", "-", "-", "survey", "-", "research"]) + "\n")
json.dump({"prs": {"r": []}, "states": {}}, open(os.path.join(h2, "prs.json"), "w"))
os.makedirs(os.path.join(h2, "bin")); gh = os.path.join(h2, "bin", "gh"); open(gh, "w").write("#!/bin/sh\nexit 1\n"); os.chmod(gh, 0o755)   # no network in tests
env = dict(os.environ, BQ_HOME=h2, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(h2, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_POLL="1", BQ_DRY_LEAK=LEAK,
           BQ_FIXTURE_PRS=os.path.join(h2, "prs.json"), PATH=os.path.join(h2, "bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin"))
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "run"], env=env, capture_output=True, text=True, timeout=180, cwd=h2)
def s2(id, key):
    try: return open(os.path.join(h2, "state", id, key)).read().strip()
    except OSError: return None
check("cli dry run: the runner finishes its list", r.returncode == 0 and "queue empty; stopping" in r.stdout)
check("cli dry run: no start was held for the host's load", "server load" not in r.stdout + r.stderr)
check("cli dry run: the leaking item ends done-blocked with the note",
      s2("leak-review-z", "status") == "done-blocked" and (s2("leak-review-z", "note") or "").startswith("possible secret in transcript"))
check("cli dry run: the value is nowhere, not in the files and not in the runner's output",
      FAKE_TOKEN not in r.stdout + r.stderr and not any(FAKE_TOKEN.encode() in open(os.path.join(dp, f), "rb").read() for dp, _, fn in os.walk(h2) for f in fn))
check("cli dry run: the log line and the withheld review",
      "leak-review-z: secret redacted in logs/leak-review-z/review0.json" in r.stdout
      and (s2("leak-review-z", "dry-posted") or "").splitlines() == ["state/leak-review-z/implement-summary-comment.md"])
c1 = flags(json.loads(s2("leak-review-z", "dry-cmd-implement.json"))["cmd"]); c2 = flags(json.loads(s2("g-res-z", "dry-cmd-research.json"))["cmd"])
check("cli dry run: code item adds the context pack only, research item its reports folder only",
      c1["--add-dir"] == [PACK] and c2["--add-dir"] == [os.path.join(h2, "reports", today)] and s2("g-res-z", "status") == "done")
check("cli dry run: both carry the denies", all(x in c1["--disallowedTools"] and x in c2["--disallowedTools"] for x in bq.DENY_COMMON + REQUIRED))
check("cli dry run: QUEUE.md and STATUS.md show the block without the value",
      "possible secret in transcript" in open(os.path.join(h2, "STATUS.md")).read() and "| leak-review-z | done-blocked |" in open(os.path.join(h2, "QUEUE.md")).read())
shutil.rmtree(h2, ignore_errors=True); shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all guardrail probes passed"); sys.exit(1 if fails else 0)
