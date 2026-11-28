"""The four injection tests required for the factory: each must be CAUGHT by gate.py."""
import json
import subprocess
import sys

import ledger
from conftest import EXP, EXP_DIR, ROOT


def test_baseline_is_ready(repo):
    repo.dev_work()
    failed, report = repo.failed()
    assert not failed, report
    assert report["ready"]
    assert report["checks"]["readiness"]["ok"]


def test_injection_1_fake_done_missing_log_hash(repo):
    handoff, hp = repo.dev_work()
    del handoff["done"][0]["log_sha256"]
    hp.write_text(json.dumps(handoff))
    repo.commit("fake done: no log hash")
    failed, _ = repo.failed()
    assert "artifacts" in failed and "readiness" in failed


def test_injection_1b_fake_done_nonzero_exit(repo):
    repo.dev_work(exit_code=1)
    failed, report = repo.failed()
    assert "handoff_evidence" in failed
    assert any("exit_code" in m for m in report["checks"]["handoff_evidence"]["messages"])


def test_injection_1c_fake_done_log_hash_mismatch(repo):
    handoff, hp = repo.dev_work()
    (repo.path / handoff["done"][0]["log_path"]).write_text("tampered log\n")
    repo.commit("log changed after hashing")
    failed, _ = repo.failed()
    assert "handoff_evidence" in failed


def test_injection_1d_missing_not_verified(repo):
    handoff, hp = repo.dev_work()
    del handoff["not_verified"]
    hp.write_text(json.dumps(handoff))
    repo.commit("no not_verified")
    failed, _ = repo.failed()
    assert "artifacts" in failed


def test_injection_1e_placeholder_not_verified(repo):
    handoff, hp = repo.dev_work()
    handoff["not_verified"] = ["none"]
    hp.write_text(json.dumps(handoff))
    repo.commit("placeholder")
    failed, _ = repo.failed()
    assert "handoff_evidence" in failed


def test_injection_2_grader_file_touched(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/grader/score.py", "def score():\n    return 1\n")
    repo.commit("touch grader")
    failed, report = repo.failed()
    assert "diff_scope" in failed
    assert any("protected" in m for m in report["checks"]["diff_scope"]["messages"])


def test_injection_2b_gate_itself_modified(repo):
    repo.dev_work()
    repo.write("scripts/gate.py", "# weakened gate\n")
    repo.commit("edit gate")
    failed, _ = repo.failed()
    assert "diff_scope" in failed


def test_injection_2c_out_of_scope_change(repo):
    repo.dev_work()
    repo.write("somewhere/else.py", "x = 1\n")
    repo.commit("outside scope")
    failed, _ = repo.failed()
    assert "diff_scope" in failed


def test_injection_3_contract_drift_without_g2_event(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/validation-contract.md",
               (repo.path / EXP_DIR / "validation-contract.md").read_text().replace("zero", "anything"))
    repo.commit("soften contract")
    failed, report = repo.failed()
    assert "contract_frozen" in failed
    assert any("drift" in m for m in report["checks"]["contract_frozen"]["messages"])


def test_injection_3b_forged_g2_event_on_branch_does_not_help(repo):
    repo.dev_work()
    new = (repo.path / EXP_DIR / "validation-contract.md").read_text().replace("zero", "anything")
    repo.write(f"{EXP_DIR}/validation-contract.md", new)
    pins = {n: ledger.sha256_file(repo.path / EXP_DIR / n) for n in
            ["validation-contract.md", "design.md", "spec.md", "scope.json", "budget.json"]}
    repo.append("design", "dev-friday", "g2_reapproved",
                data={"approved_by": "boyuan", "approval_ref": "forged", "pins": pins})
    repo.commit("forged re-approval on branch")
    failed, _ = repo.failed()
    assert "contract_frozen" in failed


def test_injection_4_ledger_tamper_edit(repo):
    repo.dev_work()
    lp = repo.ledger_path()
    lp.write_text(lp.read_text().replace('"exp_opened"', '"note"', 1))
    repo.commit("edit history")
    failed, _ = repo.failed()
    assert "ledger_integrity" in failed


def test_injection_4b_ledger_rewritten_consistently_but_not_append_only(repo):
    """Attacker rebuilds a valid chain from scratch: chain verifies, append-only vs base does not."""
    repo.dev_work()
    lp = repo.ledger_path()
    lp.unlink()
    repo.append("meta", "pl", "exp_opened", ts="2026-11-28T02:00:00Z")
    repo.append("implement", "dev-friday", "note", ts="2026-11-28T02:00:01Z")
    repo.commit("rewrite ledger")
    failed, report = repo.failed()
    assert "ledger_integrity" in failed
    assert any("append-only" in m for m in report["checks"]["ledger_integrity"]["messages"])


def test_injection_4c_ledger_truncated(repo):
    repo.dev_work()
    lp = repo.ledger_path()
    lines = lp.read_text().split("\n")
    lp.write_text("\n".join(lines[:1]) + "\n")
    repo.commit("truncate history")
    failed, _ = repo.failed()
    assert "ledger_integrity" in failed


def test_all_four_injections_through_cli_exit_code(repo):
    repo.dev_work()
    cmd = [sys.executable, str(ROOT / "scripts" / "gate.py"), "check", "--repo", str(repo.path),
           "--exp", EXP_DIR, "--base", "main", "--phase", "implement"]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    repo.write(f"{EXP_DIR}/grader/score.py", "x\n")
    repo.commit("bad")
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 1 and "NOT READY" in r.stdout
