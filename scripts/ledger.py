#!/usr/bin/env python3
"""Append-only, hash-chained experiment ledger (stdlib only).

One JSON object per line in experiments/<exp_id>/ledger.jsonl. Each event carries
prev_hash (hash of the previous event, 64 zeros for the first) and its own hash
(sha256 over the canonical JSON of the event without the 'hash' field).

The chain DETECTS edits, deletions and reordering. It cannot PREVENT them by an actor
who can rewrite the whole file; gate.py therefore also checks that the branch ledger is a
byte-for-byte extension of the ledger on the trusted base branch.

Usage:
  ledger.py append --ledger L --exp-id E --stage S --actor A --event EV
                   [--claim C] [--ref R]... [--evidence PATH[=SHA256]]... [--data JSON]
  ledger.py verify L [--expect-head HASH]
  ledger.py head L
  ledger.py show L
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import minischema  # noqa: E402

GENESIS = "0" * 64
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "ledger-event.schema.json"
_SCHEMA = None


def schema():
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return _SCHEMA


def canonical(event):
    body = {k: v for k, v in event.items() if k != "hash"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(event):
    return hashlib.sha256(canonical(event).encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def verify_text(text):
    """Verify ledger content. Returns (ok, errors, events, head_hash)."""
    errors = []
    events = []
    if text == "":
        return True, [], [], GENESIS
    if not text.endswith("\n"):
        errors.append("ledger does not end with a newline (truncated write?)")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    prev = GENESIS
    for i, line in enumerate(lines):
        where = f"line {i + 1}"
        if line.strip() == "":
            errors.append(f"{where}: blank line")
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError as e:
            errors.append(f"{where}: invalid JSON ({e.msg})")
            prev = None
            continue
        errs = minischema.validate(ev, schema())
        if errs:
            errors += [f"{where}: {e}" for e in errs]
        if ev.get("seq") != i:
            errors.append(f"{where}: seq is {ev.get('seq')!r}, expected {i} (deleted/reordered line?)")
        if prev is not None and ev.get("prev_hash") != prev:
            errors.append(f"{where}: prev_hash does not match previous event (chain broken)")
        if ev.get("hash") != compute_hash(ev):
            errors.append(f"{where}: hash does not match content (event was edited)")
        if ev.get("claim") == "done" and not ev.get("evidence"):
            errors.append(f"{where}: claim 'done' without evidence")
        if i > 0 and events and ev.get("exp_id") != events[0].get("exp_id"):
            errors.append(f"{where}: exp_id differs from first event")
        events.append(ev)
        prev = ev.get("hash") if isinstance(ev.get("hash"), str) else None
    head = events[-1].get("hash") if events else GENESIS
    return (not errors), errors, events, head


def verify_file(path, expect_head=None):
    p = Path(path)
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    ok, errors, events, head = verify_text(text)
    if expect_head is not None and head != expect_head:
        ok = False
        errors.append(f"head hash {head} != expected {expect_head} (tail truncated or replaced?)")
    return ok, errors, events, head


def _norm_evidence(spec, repo_root):
    if "=" in spec:
        path, sha = spec.rsplit("=", 1)
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise SystemExit(f"bad sha256 in --evidence {spec!r}")
    else:
        path = spec
        full = Path(repo_root) / path
        if not full.is_file():
            raise SystemExit(f"evidence file not found: {full}")
        sha = sha256_file(full)
    path = Path(path).as_posix()
    if path.startswith("/") or ".." in Path(path).parts:
        raise SystemExit(f"evidence path must be repo-relative: {path}")
    return {"path": path, "sha256": sha}


def append(ledger_path, exp_id, stage, actor, event, claim=None, refs=(), evidence=(),
           data=None, ts=None, repo_root="."):
    """Append one event; refuses to extend a ledger that does not verify."""
    import fcntl

    p = Path(ledger_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        text = f.read()
        ok, errors, events, head = verify_text(text)
        if not ok:
            raise SystemExit("refusing to append, ledger does not verify:\n  " + "\n  ".join(errors))
        if events and events[0]["exp_id"] != exp_id:
            raise SystemExit(f"exp_id mismatch: ledger is for {events[0]['exp_id']}")
        ev = {
            "seq": len(events),
            "ts": ts or utc_now(),
            "exp_id": exp_id,
            "stage": stage,
            "actor": actor,
            "event": event,
            "refs": list(refs),
            "evidence": [_norm_evidence(e, repo_root) for e in evidence],
            "data": data or {},
            "prev_hash": head,
        }
        if claim is not None:
            ev["claim"] = claim
        ev["hash"] = compute_hash(ev)
        errs = minischema.validate(ev, schema())
        if errs:
            raise SystemExit("event does not match schema:\n  " + "\n  ".join(errs))
        if ev.get("claim") == "done" and not ev["evidence"]:
            raise SystemExit("claim 'done' requires --evidence")
        f.seek(0, os.SEEK_END)
        f.write(json.dumps(ev, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return ev


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("append")
    a.add_argument("--ledger", required=True)
    a.add_argument("--exp-id", required=True)
    a.add_argument("--stage", required=True)
    a.add_argument("--actor", required=True)
    a.add_argument("--event", required=True)
    a.add_argument("--claim")
    a.add_argument("--ref", action="append", default=[])
    a.add_argument("--evidence", action="append", default=[])
    a.add_argument("--data", default="{}")
    a.add_argument("--ts")
    a.add_argument("--repo-root", default=".")
    v = sub.add_parser("verify")
    v.add_argument("ledger")
    v.add_argument("--expect-head")
    h = sub.add_parser("head")
    h.add_argument("ledger")
    s = sub.add_parser("show")
    s.add_argument("ledger")
    args = ap.parse_args(argv)

    if args.cmd == "append":
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as e:
            raise SystemExit(f"--data is not valid JSON: {e}")
        ev = append(args.ledger, args.exp_id, args.stage, args.actor, args.event, args.claim,
                    args.ref, args.evidence, data, args.ts, args.repo_root)
        print(f"appended seq={ev['seq']} hash={ev['hash']}")
        return 0
    ok, errors, events, head = verify_file(args.ledger, getattr(args, "expect_head", None)) \
        if args.cmd == "verify" else verify_file(args.ledger)
    if args.cmd == "verify":
        if ok:
            print(f"OK {len(events)} events head={head}")
            return 0
        print("FAIL")
        for e in errors:
            print("  -", e)
        return 1
    if not ok:
        print("ledger does not verify; run `ledger.py verify`", file=sys.stderr)
        return 1
    if args.cmd == "head":
        print(head)
    else:
        for ev in events:
            print(f"{ev['seq']:>3} {ev['ts']} {ev['stage']:<9} {ev['actor']:<12} {ev['event']:<16} {ev.get('claim', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
