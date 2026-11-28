#!/usr/bin/env python3
"""Deterministic gate (no LLM). Stdlib only.

  gate.py check --exp experiments/<exp_id> --base <trusted-ref> --phase design|implement|release
                [--repo .] [--json] [--record]
  gate.py scan  [--repo .]        # secret / sealed-data scan over the whole working tree

The gate evaluates HEAD of --repo against the trusted --base ref (normally origin/main).
Anything that decides trust (G2 pins, scope.json, budget.json, the base ledger) is read from
the base ref, never from the branch under test.

Checks (ids): artifacts, ledger_integrity, secrets_and_sealed, contract_frozen, diff_scope,
handoff_evidence, budget, readiness. The expected set per phase is fixed in PHASE_CHECKS;
`readiness` passes only if every expected check RAN and passed ("all ran and passed",
not "nothing failed yet"). Exit code 0 iff ready.
"""
import argparse
import fnmatch  # noqa: F401  (kept for callers extending globs)
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger as L  # noqa: E402
import minischema  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"

BASE_FILES = ["brief.md", "design.md", "validation-contract.md", "spec.md", "scope.json", "budget.json", "ledger.jsonl"]
PIN_FILES = ["validation-contract.md", "design.md", "spec.md", "scope.json", "budget.json"]

PHASE_CHECKS = {
    "design": ["artifacts", "ledger_integrity", "secrets_and_sealed"],
    "implement": ["artifacts", "ledger_integrity", "secrets_and_sealed", "contract_frozen",
                  "diff_scope", "handoff_evidence", "budget"],
    # diff_scope ran at the implement phase; at release the branch also carries the verifier's files,
    # so instead the artifacts check requires that nothing but verifier/ledger/handoff files changed
    # after the commit the verdict covers.
    "release": ["artifacts", "ledger_integrity", "secrets_and_sealed", "contract_frozen",
                "handoff_evidence", "budget"],
}

# Never writable by the implementer, even if scope.json would otherwise allow it.
DEFAULT_PROTECTED = [
    "scripts/**", "schemas/**", "roles/**", ".github/**", "README.md",
    "**/validation-contract.md", "**/design.md", "**/spec.md", "**/scope.json", "**/budget.json",
    "**/brief.md", "**/verdict*", "**/evidence/**",
    "**/grader/**", "**/graders/**", "**/scorer/**", "**/__engine__/**",
    "**/hidden/**", "**/sealed/**", "**/battery/**",
]

SEALED_NAME_GLOBS = [
    "**/hidden/**", "**/sealed/**", "**/hidden_tests/**", "**/hidden_*", "**/sealed_*",
    "**/*.hidden.*", "**/*.sealed.*", "**/battery/**", "**/truth.json", "**/gold.patch", "**/test.patch",
    "**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/*.p12", "**/id_rsa*", "**/id_ed25519*",
    "**/secrets/**", "**/credentials*.json",
]
SEALED_NAME_ALLOW = ["**/.env.example", "**/.env.sample"]

SECRET_PATTERNS = [
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("github-fine-grained-token", re.compile(r"github_pat_[A-Za-z0-9_]{30,}")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("aws-access-key-id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key-block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("modal-token", re.compile(r"\ba[ks]-[A-Za-z0-9]{20,}\b")),
    ("hardcoded-credential", re.compile(
        r"(?i)\b(api[_-]?key|secret|token|passwd|password)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]")),
    ("canary-guid", re.compile(
        r"(?i)canary[^\n]{0,40}[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")),
]

BAD_NOT_VERIFIED = {"none", "n/a", "na", "nothing", "无", "-", "."}


class GateError(Exception):
    pass


def glob_to_regex(pattern):
    i, out = 0, ""
    while i < len(pattern):
        c = pattern[i]
        if pattern[i:i + 3] == "**/":
            out += "(?:.*/)?"
            i += 3
        elif pattern[i:i + 2] == "**":
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile("^" + out + "$")


def matches_any(path, patterns):
    return any(glob_to_regex(p).match(path) for p in patterns)


class Ctx:
    def __init__(self, repo, exp, base, phase):
        self.repo = Path(repo).resolve()
        self.exp = exp.rstrip("/")
        self.exp_id = Path(self.exp).name
        self.base = base
        self.phase = phase
        self._changed = None

    def git(self, *args, check=True):
        r = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True)
        if check and r.returncode != 0:
            raise GateError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
        return r

    def base_text(self, relpath):
        r = self.git("show", f"{self.base}:{relpath}", check=False)
        return r.stdout if r.returncode == 0 else None

    def head_path(self, relpath):
        return self.repo / relpath

    def changed_files(self):
        if self._changed is None:
            out = self.git("diff", "--name-only", "--no-renames", f"{self.base}...HEAD").stdout
            self._changed = [x for x in out.split("\n") if x]
        return self._changed

    def exp_path(self, name):
        return f"{self.exp}/{name}"


def load_schema(name):
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


SCOPE_SCHEMA = {
    "type": "object", "required": ["allowed_globs"],
    "properties": {
        "allowed_globs": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
        "protected_globs": {"type": "array", "items": {"type": "string", "minLength": 1}},
    },
}
BUDGET_SCHEMA = {
    "type": "object", "required": ["max_fix_rounds", "max_cost_usd"],
    "properties": {
        "max_fix_rounds": {"type": "integer", "minimum": 0},
        "max_cost_usd": {"type": "number", "minimum": 0},
    },
}


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except (OSError, json.JSONDecodeError) as e:
        return None, f"{path}: {e}"


# ---------------------------------------------------------------- checks

def check_artifacts(ctx):
    errs = []
    status = ctx.git("status", "--porcelain").stdout.strip()
    if status:
        errs.append("working tree is not clean (gate judges commits; commit or remove changes):\n    "
                    + status.replace("\n", "\n    "))
    if not (ctx.repo / ctx.exp).is_dir():
        return [f"experiment directory missing: {ctx.exp}"]
    for name in BASE_FILES:
        if not ctx.head_path(ctx.exp_path(name)).is_file():
            errs.append(f"missing required artifact: {ctx.exp_path(name)}")
    contract = ctx.head_path(ctx.exp_path("validation-contract.md"))
    if contract.is_file():
        text = contract.read_text(encoding="utf-8")
        parts = re.split(r"(?m)^### (?=VAL-)", text)[1:]
        if not parts:
            errs.append("validation-contract.md has no '### VAL-*' assertions")
        for part in parts:
            vid = part.split("\n", 1)[0].strip()[:40]
            if not re.search(r"(?m)^Tool:", part) or not re.search(r"(?m)^Evidence:", part):
                errs.append(f"contract assertion '{vid}' lacks a 'Tool:' or 'Evidence:' line")
    for name, schema in (("scope.json", SCOPE_SCHEMA), ("budget.json", BUDGET_SCHEMA)):
        p = ctx.head_path(ctx.exp_path(name))
        if p.is_file():
            data, err = read_json(p)
            errs += [err] if err else [f"{name}: {e}" for e in minischema.validate(data, schema)]
    handoffs = sorted(ctx.head_path(ctx.exp_path("handoff")).glob("*.json"))
    if ctx.phase in ("implement", "release") and not handoffs:
        errs.append(f"no handoff found in {ctx.exp_path('handoff')}/*.json")
    hs = load_schema("handoff.schema.json")
    for p in handoffs:
        data, err = read_json(p)
        if err:
            errs.append(err)
            continue
        errs += [f"{p.relative_to(ctx.repo)}: {e}" for e in minischema.validate(data, hs)]
    if ctx.phase == "release":
        vp = ctx.head_path(ctx.exp_path("verdict.json"))
        if not vp.is_file():
            errs.append("release requires verdict.json")
        else:
            data, err = read_json(vp)
            if err:
                errs.append(err)
            else:
                errs += [f"verdict.json: {e}" for e in minischema.validate(data, load_schema("verdict.schema.json"))]
                if not minischema.validate(data, load_schema("verdict.schema.json")):
                    if data["result"] != "go":
                        errs.append("verdict.json result is not 'go'")
                    if data["result"] == "no-go" and not data["blocking"]:
                        errs.append("no-go verdict without a blocking finding")
                    if data["verifier_model_family"] == data["implementer_model_family"]:
                        errs.append("verifier and implementer share a model family (independence rule)")
                    if "blackbox" not in data["modes"] or "trajectory" not in data["modes"]:
                        errs.append("verdict must cover both blackbox and trajectory modes")
                    if data["exp_id"] != ctx.exp_id:
                        errs.append("verdict exp_id does not match the experiment")
                    tail = ctx.git("diff", "--name-only", "--no-renames", f"{data['head_sha']}..HEAD", check=False)
                    if tail.returncode != 0:
                        errs.append("verdict head_sha is not a commit in this repo")
                    else:
                        ok_tail = [ctx.exp_path("verdict*"), ctx.exp_path("evidence/**"),
                                   ctx.exp_path("handoff/**"), ctx.exp_path("ledger.jsonl"),
                                   ctx.exp_path("decision-packet.md")]
                        for f in [x for x in tail.stdout.split("\n") if x]:
                            if not matches_any(f, ok_tail):
                                errs.append(f"file changed after the verified commit: {f}")
                    for h in handoffs:
                        hd, _ = read_json(h)
                        if hd and hd.get("model_family") == data["verifier_model_family"]:
                            errs.append(f"{h.name}: implementer model_family equals verifier's")
    return errs


def check_ledger_integrity(ctx):
    errs = []
    rel = ctx.exp_path("ledger.jsonl")
    p = ctx.head_path(rel)
    if not p.is_file():
        return [f"missing {rel}"]
    text = p.read_text(encoding="utf-8")
    ok, e, events, _ = L.verify_text(text)
    errs += [f"head ledger: {x}" for x in e]
    for ev in events:
        if ev.get("exp_id") != ctx.exp_id:
            errs.append(f"event seq {ev.get('seq')} has exp_id {ev.get('exp_id')!r}, expected {ctx.exp_id!r}")
            break
    base = ctx.base_text(rel)
    if base is not None:
        bok, be, _, _ = L.verify_text(base)
        errs += [f"base ledger: {x}" for x in be]
        if not text.startswith(base):
            errs.append("branch ledger is not an append-only extension of the base ledger "
                        "(an existing event was changed, removed or reordered)")
    return errs


def _scan_added(ctx):
    """Yield (path, lineno, pattern_name) for secret-like added lines in the diff (values never returned)."""
    out = ctx.git("diff", "-U0", "--no-renames", "--text", f"{ctx.base}...HEAD").stdout
    cur, lineno = None, 0
    for line in out.split("\n"):
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            lineno = int(m.group(1)) - 1 if m else 0
        elif line.startswith("+") and cur:
            lineno += 1
            yield from ((cur, lineno, n) for n, rx in SECRET_PATTERNS if rx.search(line[1:]))


def scan_name(path):
    return matches_any(path, SEALED_NAME_GLOBS) and not matches_any(path, SEALED_NAME_ALLOW)


def check_secrets_and_sealed(ctx):
    errs = []
    for path in ctx.changed_files():
        if scan_name(path):
            errs.append(f"sealed/hidden/secret-like file in diff: {path}")
    for path, lineno, name in _scan_added(ctx):
        errs.append(f"{name}-like string in diff at {path}:{lineno} (value not shown)")
    return errs


def scan_tree(repo):
    repo = Path(repo).resolve()
    r = subprocess.run(["git", "-C", str(repo), "ls-files", "-co", "--exclude-standard", "-z"],
                       capture_output=True, text=True)
    errs = []
    for path in [x for x in r.stdout.split("\0") if x]:
        if scan_name(path):
            errs.append(f"sealed/hidden/secret-like file: {path}")
        try:
            text = (repo / path).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.split("\n"), 1):
            for name, rx in SECRET_PATTERNS:
                if rx.search(line):
                    errs.append(f"{name}-like string at {path}:{i} (value not shown)")
    return errs


def _pins_from_base(ctx):
    base = ctx.base_text(ctx.exp_path("ledger.jsonl"))
    if base is None:
        raise GateError("no ledger on the trusted base ref; G2 approval cannot be established")
    ok, e, events, _ = L.verify_text(base)
    if not ok:
        raise GateError("base ledger does not verify: " + "; ".join(e))
    g2 = [ev for ev in events if ev["event"] in ("g2_approved", "g2_reapproved")]
    if not g2:
        raise GateError("no g2_approved event on the trusted base ledger (G2 must be merged to base first)")
    return g2[-1]


def check_contract_frozen(ctx):
    try:
        ev = _pins_from_base(ctx)
    except GateError as e:
        return [str(e)]
    errs = []
    data = ev.get("data", {})
    if data.get("approved_by") != "boyuan":
        errs.append("latest G2 event is not recorded as approved_by 'boyuan'")
    if not data.get("approval_ref"):
        errs.append("latest G2 event has no approval_ref (link to the approval)")
    pins = data.get("pins", {})
    for name in PIN_FILES:
        pin = pins.get(name)
        p = ctx.head_path(ctx.exp_path(name))
        if not pin:
            errs.append(f"G2 event does not pin {name}")
        elif not p.is_file():
            errs.append(f"pinned file missing: {ctx.exp_path(name)}")
        elif L.sha256_file(p) != pin:
            errs.append(f"{name} changed after G2 approval (contract drift) without a g2_reapproved event on base")
    return errs


def check_diff_scope(ctx):
    scope_text = ctx.base_text(ctx.exp_path("scope.json"))
    if scope_text is None:
        return ["scope.json not present on the trusted base ref"]
    try:
        scope = json.loads(scope_text)
    except json.JSONDecodeError as e:
        return [f"base scope.json invalid: {e}"]
    errs = [f"base scope.json: {e}" for e in minischema.validate(scope, SCOPE_SCHEMA)]
    if errs:
        return errs
    allowed = scope["allowed_globs"] + [ctx.exp_path("handoff/**"), ctx.exp_path("ledger.jsonl")]
    protected = DEFAULT_PROTECTED + scope.get("protected_globs", [])
    for path in ctx.changed_files():
        if matches_any(path, protected):
            errs.append(f"protected path modified: {path}")
        elif not matches_any(path, allowed):
            errs.append(f"change outside allowed scope: {path}")
    return errs


def check_handoff_evidence(ctx):
    errs = []
    handoffs = sorted(ctx.head_path(ctx.exp_path("handoff")).glob("*.json"))
    if not handoffs:
        return ["no handoffs to check"]
    for hp in handoffs:
        name = hp.relative_to(ctx.repo).as_posix()
        h, err = read_json(hp)
        if err:
            errs.append(err)
            continue
        if minischema.validate(h, load_schema("handoff.schema.json")):
            errs.append(f"{name}: schema-invalid (see artifacts check)")
            continue
        if h["exp_id"] != ctx.exp_id:
            errs.append(f"{name}: exp_id {h['exp_id']!r} != {ctx.exp_id!r}")
        for key in ("base_sha", "head_sha"):
            if ctx.git("cat-file", "-e", f"{h[key]}^{{commit}}", check=False).returncode != 0:
                errs.append(f"{name}: {key} {h[key][:12]} is not a commit in this repo")
        if ctx.git("merge-base", "--is-ancestor", h["head_sha"], "HEAD", check=False).returncode != 0:
            errs.append(f"{name}: head_sha is not an ancestor of HEAD")
        for nv in h["not_verified"]:
            if nv.strip().lower().rstrip(".") in BAD_NOT_VERIFIED:
                errs.append(f"{name}: not_verified item {nv!r} is a placeholder; write 'none: <reason>' or the real gaps")
        for i, d in enumerate(h["done"]):
            tag = f"{name}: done[{i}] ({d['item'][:40]})"
            if d["exit_code"] != 0:
                errs.append(f"{tag}: claimed done but exit_code is {d['exit_code']}")
            lp = Path(d["log_path"])
            if lp.is_absolute() or ".." in lp.parts:
                errs.append(f"{tag}: log_path must be repo-relative without '..'")
                continue
            full = (ctx.repo / lp)
            if not full.is_file():
                errs.append(f"{tag}: log file {d['log_path']} not found in the repo")
            elif L.sha256_file(full) != d["log_sha256"]:
                errs.append(f"{tag}: log_sha256 does not match {d['log_path']}")
    return errs


def check_budget(ctx):
    text = ctx.base_text(ctx.exp_path("budget.json"))
    if text is None:
        return ["budget.json not present on the trusted base ref"]
    try:
        budget = json.loads(text)
    except json.JSONDecodeError as e:
        return [f"base budget.json invalid: {e}"]
    errs = [f"base budget.json: {e}" for e in minischema.validate(budget, BUDGET_SCHEMA)]
    if errs:
        return errs
    ok, e, events, _ = L.verify_text(ctx.head_path(ctx.exp_path("ledger.jsonl")).read_text(encoding="utf-8"))
    if not ok:
        return ["cannot evaluate budget: head ledger does not verify"]
    rounds = sum(1 for ev in events if ev["event"] == "fix_round_started")
    cost = sum(float(ev["data"].get("cost_usd", 0)) for ev in events if ev["event"] == "budget")
    if rounds > budget["max_fix_rounds"]:
        errs.append(f"fix rounds {rounds} exceed max_fix_rounds {budget['max_fix_rounds']}")
    if cost > budget["max_cost_usd"]:
        errs.append(f"recorded cost ${cost:.2f} exceeds max_cost_usd ${budget['max_cost_usd']:.2f}")
    return errs


CHECKS = {
    "artifacts": check_artifacts,
    "ledger_integrity": check_ledger_integrity,
    "secrets_and_sealed": check_secrets_and_sealed,
    "contract_frozen": check_contract_frozen,
    "diff_scope": check_diff_scope,
    "handoff_evidence": check_handoff_evidence,
    "budget": check_budget,
}


def run_gate(repo, exp, base, phase):
    if phase not in PHASE_CHECKS:
        raise GateError(f"unknown phase {phase}")
    ctx = Ctx(repo, exp, base, phase)
    ctx.git("rev-parse", "--verify", f"{base}^{{commit}}")
    results = {}
    for cid in PHASE_CHECKS[phase]:
        try:
            msgs = CHECKS[cid](ctx)
        except Exception as e:  # a crashing check is a failure, never a pass
            msgs = [f"check crashed: {type(e).__name__}: {e}"]
        results[cid] = {"ran": True, "ok": not msgs, "messages": msgs}
    expected = PHASE_CHECKS[phase]
    missing = [c for c in expected if c not in results]
    failed = [c for c in expected if c in results and not results[c]["ok"]]
    ready = not missing and not failed
    results["readiness"] = {
        "ran": True, "ok": ready,
        "messages": ([f"checks that did not run: {missing}"] if missing else [])
                    + ([f"failed checks: {failed}"] if failed else []),
    }
    return {"phase": phase, "exp": ctx.exp, "base": base, "ready": ready, "checks": results}


def render(report):
    lines = [f"gate phase={report['phase']} exp={report['exp']} base={report['base']}"]
    for cid, r in report["checks"].items():
        lines.append(f"  [{'PASS' if r['ok'] else 'FAIL'}] {cid}")
        for m in r["messages"]:
            lines.append(f"      - {m}")
    lines.append("READY" if report["ready"] else "NOT READY")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--repo", default=".")
    c.add_argument("--exp", required=True)
    c.add_argument("--base", default="origin/main")
    c.add_argument("--phase", required=True, choices=sorted(PHASE_CHECKS))
    c.add_argument("--json", action="store_true")
    c.add_argument("--record", action="store_true", help="append a gate_result event to the experiment ledger")
    s = sub.add_parser("scan")
    s.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    if args.cmd == "scan":
        errs = scan_tree(args.repo)
        for e in errs:
            print("FAIL", e)
        print("scan clean" if not errs else f"scan found {len(errs)} problem(s)")
        return 1 if errs else 0
    try:
        report = run_gate(args.repo, args.exp, args.base, args.phase)
    except GateError as e:
        print(f"gate error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))
    if args.record:
        L.append(Path(args.repo) / args.exp / "ledger.jsonl", Path(args.exp).name, "verify", "gate", "gate_result",
                 data={"phase": args.phase, "ready": report["ready"],
                       "failed": [k for k, v in report["checks"].items() if not v["ok"]]})
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
