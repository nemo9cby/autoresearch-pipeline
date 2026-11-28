#!/usr/bin/env python3
"""Witness (dry-run only). Stdlib only.

Reads experiments/*/ledger.jsonl (and optionally GitHub issues via `gh`) and REPORTS what a
real Witness would do. It never writes files, never sends messages, never nudges anyone.
Nudges, when enabled later, carry pointers only (issue/exp id), never content.

  witness.py [--repo .] [--now ISO8601Z] [--json] [--gh] [--strict]

Alerts: ledger_broken, stage_stale, missing_handoff, over_budget, claimed_issue_stale.
Exit code is 0 unless --strict is given and there is at least one alert.
"""
import argparse
import calendar
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger as L  # noqa: E402

STAGE_OWNER = {
    "discover": "digest", "triage": "pl", "research": "code-reader", "design": "pm-fogg",
    "implement": "dev-friday", "verify": "picky", "release": "pl", "monitor": "pl", "learn": "pl",
}
STALE_MINUTES = {
    "discover": 1440, "triage": 1440, "research": 120, "design": 240, "implement": 480,
    "verify": 240, "release": 120, "monitor": 1440, "learn": 1440,
}


def parse_ts(ts):
    return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))


def analyse_experiment(exp_dir, now):
    exp_id = exp_dir.name
    alerts = []
    lp = exp_dir / "ledger.jsonl"
    ok, errors, events, _ = L.verify_file(lp)
    if not ok:
        alerts.append({"exp": exp_id, "kind": "ledger_broken", "owner": "pl",
                       "detail": errors[:3], "would_nudge": f"pl: {exp_id} ledger does not verify (run ledger.py verify)"})
        return alerts
    if any(e["event"] == "exp_closed" for e in events):
        return alerts
    # open stages: last stage_started not followed by stage_done for the same stage
    open_stage = {}
    for e in events:
        if e["event"] == "stage_started":
            open_stage[e["stage"]] = e
        elif e["event"] == "stage_done":
            open_stage.pop(e["stage"], None)
    for stage, e in open_stage.items():
        last = max((parse_ts(x["ts"]) for x in events if x["stage"] == stage), default=parse_ts(e["ts"]))
        idle = (now - last) / 60
        limit = STALE_MINUTES.get(stage, 480)
        if idle > limit:
            owner = STAGE_OWNER.get(stage, "pl")
            alerts.append({"exp": exp_id, "kind": "stage_stale", "owner": owner, "stage": stage,
                           "detail": f"no ledger activity for {idle:.0f} min (limit {limit})",
                           "would_nudge": f"{owner}: {exp_id} stage:{stage} idle {idle:.0f} min; read the ledger and continue or report blocked"})
    done_impl = any(e["event"] == "stage_done" and e["stage"] == "implement" for e in events)
    if done_impl and not list((exp_dir / "handoff").glob("*.json")):
        alerts.append({"exp": exp_id, "kind": "missing_handoff", "owner": "dev-friday",
                       "detail": "implement stage_done without any handoff/*.json",
                       "would_nudge": f"dev-friday: {exp_id} implement marked done but no handoff found"})
    bp = exp_dir / "budget.json"
    if bp.is_file():
        try:
            budget = json.loads(bp.read_text(encoding="utf-8"))
            rounds = sum(1 for e in events if e["event"] == "fix_round_started")
            cost = sum(float(e["data"].get("cost_usd", 0)) for e in events if e["event"] == "budget")
            if rounds > budget.get("max_fix_rounds", 10 ** 9) or cost > budget.get("max_cost_usd", float("inf")):
                alerts.append({"exp": exp_id, "kind": "over_budget", "owner": "pl",
                               "detail": f"fix_rounds={rounds}, cost_usd={cost:.2f}",
                               "would_nudge": f"pl: {exp_id} over budget; escalate to boyuan"})
        except (json.JSONDecodeError, ValueError):
            alerts.append({"exp": exp_id, "kind": "over_budget", "owner": "pl",
                           "detail": "budget.json unreadable", "would_nudge": f"pl: {exp_id} budget.json unreadable"})
    return alerts


def gh_stale_claimed(now):
    try:
        r = subprocess.run(["gh", "issue", "list", "--label", "status:claimed", "--state", "open",
                            "--json", "number,title,updatedAt,labels", "--limit", "100"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return [], f"gh unavailable: {r.stderr.strip()[:120]}"
        out = []
        for i in json.loads(r.stdout):
            idle = (now - parse_ts(i["updatedAt"].replace("+00:00", "Z"))) / 60
            owner = next((x["name"].split(":", 1)[1] for x in i["labels"] if x["name"].startswith("owner:")), "pl")
            if idle > 480:
                out.append({"exp": "-", "kind": "claimed_issue_stale", "owner": owner,
                            "detail": f"#{i['number']} claimed, no update for {idle:.0f} min",
                            "would_nudge": f"{owner}: issue #{i['number']} claimed but idle {idle:.0f} min"})
        return out, None
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return [], f"gh check skipped: {e}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--now", help="override current time, e.g. 2026-11-28T03:00:00Z (for tests)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--gh", action="store_true", help="also look at open status:claimed issues via gh (read-only)")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    now = parse_ts(args.now) if args.now else time.time()
    alerts, notes = [], []
    for d in sorted((Path(args.repo) / "experiments").glob("*/")):
        if (d / "ledger.jsonl").is_file():
            alerts += analyse_experiment(d, now)
    if args.gh:
        a, note = gh_stale_claimed(now)
        alerts += a
        if note:
            notes.append(note)
    report = {"dry_run": True, "alerts": alerts, "notes": notes}
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print("WITNESS DRY-RUN (nothing is sent)")
        for a in alerts:
            print(f"  ALERT {a['kind']} exp={a['exp']} owner={a['owner']}: {a['detail']}")
            print(f"        would nudge -> {a['would_nudge']}")
        for n in notes:
            print(f"  note: {n}")
        if not alerts:
            print("  no alerts")
    return 1 if (args.strict and alerts) else 0


if __name__ == "__main__":
    sys.exit(main())
