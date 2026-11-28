import json
import subprocess
import sys

import pytest

import gate
import ledger
from conftest import EXP, EXP_DIR, ROOT


def fake_token():
    return "ghp_" + "A1b2C3d4" * 5  # built at runtime so this file never contains a literal token


def test_secret_in_diff_caught_without_echoing_value(repo):
    repo.dev_work()
    tok = fake_token()
    repo.write(f"{EXP_DIR}/impl/config.py", f'TOKEN = "{tok}"\n')
    repo.commit("leak")
    failed, report = repo.failed()
    assert "secrets_and_sealed" in failed
    assert tok not in json.dumps(report)


def test_generic_credential_assignment_caught(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/c.py", "api_" + 'key = "' + "abcdef0123456789abcdef" + '"\n')
    repo.commit("leak2")
    assert "secrets_and_sealed" in repo.failed()[0]


def test_private_key_block_caught(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/k.txt", "-----BEGIN " + "RSA PRIVATE KEY-----\nabc\n")
    repo.commit("key")
    assert "secrets_and_sealed" in repo.failed()[0]


def test_canary_guid_caught(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/n.md", "canary GUID: " + "-".join(["00000000", "1111", "2222", "3333", "444444444444"]) + "\n")
    repo.commit("canary")
    assert "secrets_and_sealed" in repo.failed()[0]


@pytest.mark.parametrize("rel", ["hidden/case1.json", "x/sealed/a.txt", "battery/truth.json", "gold.patch", "id_rsa", ".env"])
def test_sealed_and_hidden_filenames_caught(repo, rel):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/{rel}", "x\n")
    repo.commit(rel)
    failed, _ = repo.failed()
    assert "secrets_and_sealed" in failed


def test_env_example_allowed(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/.env.example", "FOO=\n")
    repo.commit("example")
    assert "secrets_and_sealed" not in repo.failed()[0]


def test_budget_exceeded(repo):
    repo.dev_work()
    repo.append("implement", "dev-friday", "budget", data={"cost_usd": 80})
    repo.commit("spend")
    failed, report = repo.failed()
    assert "budget" in failed


def test_fix_rounds_exceeded(repo):
    repo.dev_work()
    for _ in range(4):
        repo.append("implement", "pl", "fix_round_started")
    repo.commit("rounds")
    assert "budget" in repo.failed()[0]


def test_design_phase_needs_no_handoff_but_needs_contract_assertions(repo):
    failed, report = repo.failed(phase="design")
    assert not failed, report
    repo.write(f"{EXP_DIR}/validation-contract.md", "# empty contract\n")
    repo.commit("bad contract")
    failed, report = repo.failed(phase="design")
    assert "artifacts" in failed


def test_contract_assertion_without_tool_or_evidence_fails(repo):
    repo.write(f"{EXP_DIR}/validation-contract.md", "### VAL-X-001: vague\nit should work\n")
    repo.commit("vague")
    assert "artifacts" in repo.failed(phase="design")[0]


def test_dirty_working_tree_fails(repo):
    repo.dev_work()
    repo.write(f"{EXP_DIR}/impl/uncommitted.py", "x\n")
    assert "artifacts" in repo.failed()[0]


def test_missing_handoff_fails_implement(repo):
    failed, _ = repo.failed(phase="implement")
    assert "artifacts" in failed and "handoff_evidence" in failed


def test_readiness_is_not_green_when_any_expected_check_fails(repo):
    repo.dev_work()
    report = repo.gate()
    assert set(report["checks"]) == set(gate.PHASE_CHECKS["implement"]) | {"readiness"}
    repo.write("scripts/x.py", "x\n")
    repo.commit("oops")
    r = repo.gate()
    assert not r["ready"] and not r["checks"]["readiness"]["ok"]


def test_crashing_check_is_a_failure(repo, monkeypatch):
    repo.dev_work()

    def boom(ctx):
        raise RuntimeError("boom")

    monkeypatch.setitem(gate.CHECKS, "budget", boom)
    failed, report = repo.failed()
    assert "budget" in failed and not report["ready"]


def verdict(repo, handoff, **over):
    v = {
        "exp_id": EXP, "verifier_actor": "picky", "verifier_model_family": "gpt",
        "implementer_model_family": handoff["model_family"], "session_id": "sess-1",
        "modes": ["blackbox", "trajectory"], "base_sha": handoff["base_sha"], "head_sha": repo.git("rev-parse", "HEAD"),
        "result": "go", "checks": [], "blocking": [], "advisory": [], "not_run": [],
        "created_at": "2026-11-28T03:00:00Z",
    }
    v.update(over)
    repo.write(f"{EXP_DIR}/verdict.json", json.dumps(v))
    repo.commit("verdict")


def test_release_passes_with_independent_go_verdict(repo):
    handoff, _ = repo.dev_work()
    verdict(repo, handoff)
    failed, report = repo.failed(phase="release")
    assert not failed, report


def test_release_rejects_same_model_family(repo):
    handoff, _ = repo.dev_work()
    verdict(repo, handoff, verifier_model_family="claude")
    assert "artifacts" in repo.failed(phase="release")[0]


def test_release_rejects_no_go_and_missing_verdict(repo):
    handoff, _ = repo.dev_work()
    assert "artifacts" in repo.failed(phase="release")[0]
    verdict(repo, handoff, result="no-go",
            blocking=[{"location": "a.py:1", "evidence_quote": "q", "trigger": "t", "consequence": "c"}])
    assert "artifacts" in repo.failed(phase="release")[0]


def test_release_rejects_code_changed_after_verified_commit(repo):
    handoff, _ = repo.dev_work()
    verdict(repo, handoff)
    repo.write(f"{EXP_DIR}/impl/sanitize.py", "print('changed after verification')\n")
    repo.commit("sneak")
    assert "artifacts" in repo.failed(phase="release")[0]


def test_scan_tree_cli(tmp_path):
    r = subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)])
    (tmp_path / "ok.txt").write_text("fine\n")
    cmd = [sys.executable, str(ROOT / "scripts" / "gate.py"), "scan", "--repo", str(tmp_path)]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    (tmp_path / "bad.txt").write_text(f"x = {fake_token()}\n")
    assert subprocess.run(cmd, capture_output=True).returncode == 1


def test_repository_itself_is_clean():
    assert gate.scan_tree(ROOT) == []


def test_record_appends_gate_result_event(repo):
    repo.dev_work()
    cmd = [sys.executable, str(ROOT / "scripts" / "gate.py"), "check", "--repo", str(repo.path), "--exp", EXP_DIR,
           "--base", "main", "--phase", "implement", "--record"]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    events = ledger.verify_file(repo.ledger_path())[2]
    assert events[-1]["event"] == "gate_result" and events[-1]["data"]["ready"] is True
