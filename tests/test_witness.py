import json
import subprocess
import sys

import ledger
import witness
from conftest import EXP, EXP_DIR, ROOT


def run(repo, now):
    cmd = [sys.executable, str(ROOT / "scripts" / "witness.py"), "--repo", str(repo.path), "--now", now, "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_stale_stage_reported_with_pointer_only_nudge(repo):
    repo.append("implement", "pl", "stage_started", ts="2026-11-28T01:00:00Z")
    rep = run(repo, "2026-11-28T20:00:00Z")
    kinds = {a["kind"] for a in rep["alerts"]}
    assert "stage_stale" in kinds and rep["dry_run"] is True
    nudge = next(a for a in rep["alerts"] if a["kind"] == "stage_stale")
    assert nudge["owner"] == "dev-friday" and EXP in nudge["would_nudge"]


def test_fresh_stage_not_reported(repo):
    repo.append("implement", "pl", "stage_started", ts="2026-11-28T01:00:00Z")
    assert run(repo, "2026-11-28T01:30:00Z")["alerts"] == []


def test_broken_ledger_reported(repo):
    lp = repo.ledger_path()
    lp.write_text(lp.read_text().replace('"exp_opened"', '"note"', 1))
    assert {a["kind"] for a in run(repo, "2026-11-28T02:00:00Z")["alerts"]} == {"ledger_broken"}


def test_missing_handoff_and_over_budget(repo):
    repo.append("implement", "dev-friday", "stage_done", ts="2026-11-28T01:10:00Z")
    repo.append("implement", "dev-friday", "budget", data={"cost_usd": 999}, ts="2026-11-28T01:11:00Z")
    kinds = {a["kind"] for a in run(repo, "2026-11-28T01:12:00Z")["alerts"]}
    assert {"missing_handoff", "over_budget"} <= kinds


def test_closed_experiment_is_ignored(repo):
    repo.append("implement", "pl", "stage_started", ts="2026-11-28T01:00:00Z")
    repo.append("meta", "pl", "exp_closed", ts="2026-11-28T01:05:00Z")
    assert run(repo, "2026-11-29T20:00:00Z")["alerts"] == []


def test_witness_is_read_only(repo):
    repo.append("implement", "pl", "stage_started", ts="2026-11-28T01:00:00Z")
    before = repo.ledger_path().read_bytes()
    status_before = repo.git("status", "--porcelain")
    run(repo, "2026-11-29T20:00:00Z")
    assert repo.ledger_path().read_bytes() == before
    assert repo.git("status", "--porcelain") == status_before
