"""queue-08b-scan-linear: the code-span backtick rule in ss_scan walks each line once. Run: python3 -I tests/test_scan_linear.py

What it proves:
- Equivalence: on small samples (odd and even backtick counts before `=`, a backticked value after an earlier closed code
  span, a match the opener rule skips before a counted one, quoted and bare values, CRLF lines) and on a seeded fuzz, the
  assignment findings of ss_scan equal those of a verbatim copy of the old rule, which counted backticks from the start of
  the line for every match.
- Linear time: one line of at least 2 MB full of backticked assignments scans in under 8 s of CPU time (the rest of
  ss_scan's regex passes, unchanged and linear, already take about 1.2 s on that line, so a 2 s bound would flake), the
  time about doubles from 1 MB to 2 MB, and the old rule would need more than 8 s on the same line (its work is counted
  exactly and priced at its counting rate measured here; it comes out at over a minute).
CPU time (time.process_time) is used, not wall time, so a busy host does not make the bound flaky.
Every credential name is built at run time from pieces, so this file holds no secret shape itself."""
import os, sys, tempfile, importlib.util, json, random, time, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqscanlin-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def j(*parts): return "".join(parts)
ASSIGN_KINDS = ("base58-key", "credential-assignment")   # only the SS_ASSIGN loop yields these two kinds

def old_assign(text, work=None):
    """The SS_ASSIGN loop of ss_scan before queue-08b, verbatim apart from the optional work counter (characters counted)."""
    hits = []; n = len(text); pos = 0
    while True:
        nl = text.find("\n", pos); end = n if nl < 0 else nl
        body = text[pos:end]
        if body.endswith("\r"): body = body[:-1]
        if body:
            for m in bq.SS_ASSIGN.finditer(body):
                if m.group(5) is not None and body[m.end():m.end() + 1] in ("(", "[", "{"): continue
                g = 4 if m.group(4) is not None else 5
                if g == 4 and m.group(3) == "`":
                    if work is not None: work[0] += m.start(3)
                    if body.count("`", 0, m.start(3)) % 2 == 1: continue
                name, value, span = m.group(2), m.group(g) or "", (pos + m.start(g), pos + m.end(g))
                if bq.SS_B58_NAME.search(name) and not bq.SS_PUB_NAME.fullmatch(name) and bq.SS_B58_SHORT.fullmatch(value): hits.append(span + ("base58-key",))
                if bq.SS_CRED_NAME.search(bq._ss_camel(name)) and bq._ss_literal(value, g == 4): hits.append(span + ("credential-assignment",))
        if nl < 0: break
        pos = nl + 1
    return sorted(hits)
def old_work(line):
    """The characters the old rule hands to body.count on one line, without paying for them (same skips as old_assign)."""
    w = 0
    for m in bq.SS_ASSIGN.finditer(line):
        if m.group(5) is not None and line[m.end():m.end() + 1] in ("(", "[", "{"): continue
        if m.group(4) is not None and m.group(3) == "`": w += m.start(3)
    return w
def new_assign(text): return sorted(h for h in bq.ss_scan(text) if h[2] in ASSIGN_KINDS)

# ---------- equivalence on small samples ----------
PW = j("pass", "word"); AK = j("api", "_key"); SK = j("seed", "Key")
VAL = j("Zq7-", "Xw2L", "m9Pq"); B58V = "".join("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[(i * 7 + 3) % 58] for i in range(40))
SAMPLES = [
    f"{PW}=`{VAL}`",                                    # even (0) backticks before the value: a quoted value
    f"see `x` {PW}=`{VAL}`",                            # even (2): an earlier closed code span, then a quoted value
    f"set `{PW}=` and then `{VAL}` here",               # odd (1): the backtick behind = closes a code span
    f"`a` `b {PW}=`{VAL}`",                             # odd (3)
    f"{AK}=load(x) then {PW}=`{VAL}`",                  # a match the opener rule skips, then a counted match
    f"{AK}=load(x) `y` {PW}=`{VAL}` `{AK}=`{VAL}`",     # skipped, closed span, counted, then an odd-count match
    f"{PW}=`{VAL}` {AK}=`{VAL}` `z {SK}=`{B58V}`",      # several counted matches with growing counts
    f"{SK}=`{B58V}`\r\n`q` {PW}=`{VAL}`\r\n{AK}={VAL}\r\n",   # CRLF lines
    f"{PW}=\"{VAL}\" `a` {AK}='{VAL}' {SK}={B58V}",     # quoted with " and ', bare value: no backtick rule involved
    f"line one `\n{PW}=`{VAL}`\n`` {AK}=`{VAL}`",       # the count restarts on every line
]
for i, s in enumerate(SAMPLES):
    check(f"equivalence: sample {i} matches the old rule", new_assign(s) == old_assign(s))
check("equivalence: the samples are not vacuous (both counted and skipped backtick matches give findings)",
      sum(len(old_assign(s)) for s in SAMPLES) >= 8 and any(not old_assign(s) for s in SAMPLES[2:4]))

# ---------- equivalence on a seeded fuzz ----------
rng = random.Random(8)
TOKENS = ["`", "`", "`", "=", ":", " ", " ", PW, AK, SK, "x", VAL, B58V, "(", "[", "\"", "'", "\r\n", "\n", "a=`b`", f"{PW}=`{VAL}`", "load(", ";"]
for k in range(3000):
    s = "".join(rng.choice(TOKENS) for _ in range(rng.randint(1, 30)))
    if new_assign(s) != old_assign(s): check(f"equivalence: fuzz case {k} matches the old rule ({s!r})", False); break

# ---------- linear time on one long line ----------
UNIT = f"see `x`, then {PW}=`{VAL}` and a=`b`; "     # two counted backtick assignments, one credential, per unit
line = UNIT * (2 * 1024 * 1024 // len(UNIT) + 1)
check("long line: at least 2 MB on one line", len(line) >= 2 * 1024 * 1024 and "\n" not in line)
BOUND = 8.0   # CPU seconds for 2 MB: the scan's other (linear) regex passes alone take about 1.2 s on the netcup host
half = line[:len(line) // 2]
t0 = time.process_time(); bq.ss_scan(half); t_half = time.process_time() - t0
t0 = time.process_time(); hits = bq.ss_scan(line); t_new = time.process_time() - t0
check(f"long line: the scan takes under {BOUND:.0f} s of CPU time (took {t_new:.2f} s)", t_new < BOUND)
check(f"long line: doubling the line about doubles the time, not quadruples it ({t_half:.2f} s -> {t_new:.2f} s)", t_new < 3.0 * max(t_half, 0.05))
check("long line: the findings are real (one credential per unit)", sum(1 for h in hits if h[2] == "credential-assignment") >= len(line) // len(UNIT))
# The old rule on the same line: count its work exactly (characters it hands to body.count, without paying for them), price
# it at the counting rate the old rule reaches here on a 256 kB prefix, and require that this exceeds the bound. The rate is
# taken after subtracting the new rule's whole scan of the prefix, so it is overstated and the prediction understated.
work = old_work(line)
probe = line[:256 * 1024]; pw = [0]
t0 = time.process_time(); old_probe = old_assign(probe, pw); t_old = time.process_time() - t0
t0 = time.process_time(); new_probe = new_assign(probe); t_probe_new = time.process_time() - t0
rate = pw[0] / max(t_old - t_probe_new, 1e-3)             # characters per CPU second for the old rule's counting
predicted = work / rate
check(f"old rule: predicted {predicted:.1f} s of CPU for the 2 MB line, over the {BOUND:.0f} s bound", predicted > BOUND)
check("old rule: the work count matches the counter inside the old rule", pw[0] == old_work(probe))
check("old rule: the 256 kB prefix gives the same findings as the new rule", old_probe == new_probe)
print(f"new rule 2 MB: {t_new:.2f} s CPU; old rule 256 kB: {t_old:.2f} s CPU; old rule 2 MB predicted: {predicted:.0f} s")
shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all scan-linear probes passed"); sys.exit(1 if fails else 0)
