import json
import subprocess
import sys

import pytest

import ledger
from conftest import EXP, ROOT


def mk(tmp_path, n=3):
    p = tmp_path / "ledger.jsonl"
    for i in range(n):
        ledger.append(p, EXP, "research", "code-reader", "note", data={"i": i}, ts=f"2026-11-28T01:00:0{i}Z")
    return p


def test_append_and_verify(tmp_path):
    p = mk(tmp_path)
    ok, errors, events, head = ledger.verify_file(p)
    assert ok, errors
    assert [e["seq"] for e in events] == [0, 1, 2]
    assert events[0]["prev_hash"] == ledger.GENESIS
    assert head == events[-1]["hash"]


def test_edit_detected(tmp_path):
    p = mk(tmp_path)
    lines = p.read_text().split("\n")
    ev = json.loads(lines[1])
    ev["data"]["i"] = 99
    lines[1] = json.dumps(ev, sort_keys=True, separators=(",", ":"))
    p.write_text("\n".join(lines))
    ok, errors, *_ = ledger.verify_file(p)
    assert not ok and any("edited" in e for e in errors)


def test_edit_with_recomputed_hash_breaks_chain(tmp_path):
    p = mk(tmp_path)
    lines = p.read_text().split("\n")
    ev = json.loads(lines[0])
    ev["data"]["x"] = 1
    ev["hash"] = ledger.compute_hash(ev)
    lines[0] = json.dumps(ev, sort_keys=True, separators=(",", ":"))
    p.write_text("\n".join(lines))
    ok, errors, *_ = ledger.verify_file(p)
    assert not ok and any("chain broken" in e for e in errors)


def test_deleted_middle_line_detected(tmp_path):
    p = mk(tmp_path, 4)
    lines = p.read_text().split("\n")
    del lines[1]
    p.write_text("\n".join(lines))
    ok, errors, *_ = ledger.verify_file(p)
    assert not ok


def test_tail_truncation_detected_with_expected_head(tmp_path):
    p = mk(tmp_path, 3)
    head = ledger.verify_file(p)[3]
    lines = p.read_text().split("\n")
    p.write_text("\n".join(lines[:2]) + "\n")
    ok, errors, *_ = ledger.verify_file(p, expect_head=head)
    assert not ok and any("expected" in e for e in errors)


def test_done_claim_requires_evidence(tmp_path):
    with pytest.raises(SystemExit):
        ledger.append(tmp_path / "l.jsonl", EXP, "implement", "dev-friday", "handoff", claim="done")


def test_append_refuses_broken_ledger(tmp_path):
    p = mk(tmp_path)
    p.write_text(p.read_text().replace("research", "design", 1))
    with pytest.raises(SystemExit):
        ledger.append(p, EXP, "research", "pl", "note")


def test_evidence_sha_is_computed(tmp_path):
    f = tmp_path / "x.log"
    f.write_text("hello")
    ev = ledger.append(tmp_path / "l.jsonl", EXP, "implement", "dev-friday", "handoff", claim="done",
                       evidence=["x.log"], repo_root=tmp_path)
    assert ev["evidence"][0]["sha256"] == ledger.sha256_file(f)


def test_cli_roundtrip(tmp_path):
    p = tmp_path / "l.jsonl"
    cmd = [sys.executable, str(ROOT / "scripts" / "ledger.py")]
    r = subprocess.run(cmd + ["append", "--ledger", str(p), "--exp-id", EXP, "--stage", "meta", "--actor", "pl",
                              "--event", "exp_opened"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert subprocess.run(cmd + ["verify", str(p)], capture_output=True).returncode == 0
    p.write_text(p.read_text().replace("exp_opened", "exp_closed"))
    assert subprocess.run(cmd + ["verify", str(p)], capture_output=True).returncode == 1
