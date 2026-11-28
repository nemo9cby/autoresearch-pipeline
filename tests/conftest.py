import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gate  # noqa: E402
import ledger  # noqa: E402

EXP = "exp-t"
EXP_DIR = f"experiments/{EXP}"

CONTRACT = """# Validation contract (test)

### VAL-SELF-001: do-nothing scores zero
Tool: official grader
Evidence: grader log sha256

### VAL-TWO-001: two-sided grading
Tool: official grader
Evidence: grader log sha256
"""


class Repo:
    def __init__(self, path):
        self.path = Path(path)
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True, env=self.env)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def write(self, rel, text):
        p = self.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit(self, msg="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def ledger_path(self):
        return self.path / EXP_DIR / "ledger.jsonl"

    def append(self, stage, actor, event, **kw):
        kw.setdefault("ts", "2026-11-28T01:00:00Z")
        return ledger.append(self.ledger_path(), EXP, stage, actor, event, repo_root=self.path, **kw)

    def gate(self, phase="implement", base="main"):
        return gate.run_gate(self.path, EXP_DIR, base, phase)

    def failed(self, phase="implement", base="main"):
        r = self.gate(phase, base)
        return {k for k, v in r["checks"].items() if not v["ok"]}, r

    def dev_work(self, feature="f1", code="print('sanitize')\n", exit_code=0):
        """Dev commit: code, then log + handoff + ledger event."""
        self.write(f"{EXP_DIR}/impl/sanitize.py", code)
        code_sha = self.commit("impl")
        log = self.write(f"{EXP_DIR}/handoff/logs/{feature}.log", "ran ok\n")
        handoff = {
            "feature_id": feature, "exp_id": EXP, "actor": "dev-friday", "model_family": "claude",
            "base_sha": self.git("rev-parse", "main"), "head_sha": code_sha,
            "done": [{"item": "sanitizer runs", "cmd": "python impl/sanitize.py", "exit_code": exit_code,
                      "log_path": f"{EXP_DIR}/handoff/logs/{feature}.log", "log_sha256": ledger.sha256_file(log)}],
            "not_done": [], "not_verified": ["hidden layouts were not run"],
            "discovered_issues": [], "deviations_from_spec": [],
        }
        hp = self.write(f"{EXP_DIR}/handoff/{feature}.json", json.dumps(handoff, indent=2))
        self.append("implement", "dev-friday", "handoff", claim="done",
                    evidence=[f"{EXP_DIR}/handoff/{feature}.json"])
        self.commit("handoff")
        return handoff, hp


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "repo")
    r.path.mkdir()
    r.git("init", "-q", "-b", "main")
    r.write(f"{EXP_DIR}/brief.md", "# brief (facts only)\n")
    r.write(f"{EXP_DIR}/design.md", "# design\n")
    r.write(f"{EXP_DIR}/validation-contract.md", CONTRACT)
    r.write(f"{EXP_DIR}/spec.md", "# spec\n")
    r.write(f"{EXP_DIR}/scope.json", json.dumps({"allowed_globs": [f"{EXP_DIR}/impl/**"]}))
    r.write(f"{EXP_DIR}/budget.json", json.dumps({"max_fix_rounds": 3, "max_cost_usd": 50}))
    r.append("meta", "pl", "exp_opened")
    pins = {n: ledger.sha256_file(r.path / EXP_DIR / n) for n in gate.PIN_FILES}
    r.append("design", "pl", "g2_approved",
             data={"approved_by": "boyuan", "approval_ref": "https://example.invalid/approval/1", "pins": pins})
    r.commit("base: G2 approved")
    r.git("checkout", "-q", "-b", "exp/exp-t")
    return r
