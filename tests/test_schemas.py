import copy
import json

import minischema
from conftest import ROOT

HANDOFF = json.loads((ROOT / "schemas" / "handoff.schema.json").read_text())
VERDICT = json.loads((ROOT / "schemas" / "verdict.schema.json").read_text())
SHA = "a" * 64
GIT = "b" * 40

GOOD_HANDOFF = {
    "feature_id": "f1", "exp_id": "exp-t", "actor": "dev", "model_family": "claude",
    "base_sha": GIT, "head_sha": GIT,
    "done": [{"item": "i", "cmd": "c", "exit_code": 0, "log_path": "p", "log_sha256": SHA}],
    "not_done": [], "not_verified": ["x"], "discovered_issues": [], "deviations_from_spec": [],
}


def test_good_handoff_valid():
    assert minischema.validate(GOOD_HANDOFF, HANDOFF) == []


def test_handoff_requires_not_verified_and_nonempty():
    h = copy.deepcopy(GOOD_HANDOFF)
    del h["not_verified"]
    assert minischema.validate(h, HANDOFF)
    h["not_verified"] = []
    assert minischema.validate(h, HANDOFF)


def test_done_item_requires_cmd_exit_code_log_sha():
    for key in ("cmd", "exit_code", "log_sha256"):
        h = copy.deepcopy(GOOD_HANDOFF)
        del h["done"][0][key]
        assert minischema.validate(h, HANDOFF), key
    h = copy.deepcopy(GOOD_HANDOFF)
    h["done"][0]["log_sha256"] = "xyz"
    assert minischema.validate(h, HANDOFF)
    h = copy.deepcopy(GOOD_HANDOFF)
    h["done"][0]["exit_code"] = True  # bool is not an integer exit code
    assert minischema.validate(h, HANDOFF)


def test_blocking_finding_needs_four_fields():
    v = {"exp_id": "exp-t", "verifier_actor": "p", "verifier_model_family": "gpt", "implementer_model_family": "claude",
         "session_id": "s", "modes": ["blackbox"], "base_sha": GIT, "head_sha": GIT, "result": "no-go", "checks": [],
         "blocking": [{"location": "l", "evidence_quote": "q", "trigger": "t", "consequence": "c"}],
         "advisory": [], "not_run": [], "created_at": "2026-11-28T00:00:00Z"}
    assert minischema.validate(v, VERDICT) == []
    del v["blocking"][0]["consequence"]
    assert minischema.validate(v, VERDICT)
