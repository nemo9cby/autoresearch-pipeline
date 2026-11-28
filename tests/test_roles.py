import re

import pytest

from conftest import ROOT

ROLES = ["pl", "pm-fogg", "dev-friday", "picky", "code-reader", "researcher", "digest"]
SECTIONS = ["## 定位", "## 输入", "## 输出", "## 禁止", "## 指令", "## Handoff 格式"]


def instruction_lines(text):
    count, active = 0, False
    for line in text.split("\n"):
        if line.startswith("## "):
            active = line.startswith("## 禁止") or line.startswith("## 指令")
            continue
        if active and re.match(r"^(- |\d+\.)", line):
            count += 1
    return count


@pytest.mark.parametrize("role", ROLES)
def test_role_page(role):
    text = (ROOT / "roles" / f"{role}.md").read_text(encoding="utf-8")
    for s in SECTIONS:
        assert s in text, f"{role}: missing section {s}"
    n = instruction_lines(text)
    assert 1 <= n <= 40, f"{role}: {n} instructions (limit 40)"
    assert len(text.split("\n")) <= 90, f"{role}: longer than one page"


def test_all_roles_forbid_committing_sealed_or_secrets():
    for role in ROLES:
        text = (ROOT / "roles" / f"{role}.md").read_text(encoding="utf-8")
        assert "sealed" in text and ("密钥" in text or "token" in text), role
