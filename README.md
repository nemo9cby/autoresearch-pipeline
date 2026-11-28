# autoresearch-pipeline — 软件工厂式自动研究流水线

多 bot 协作的自动化 post-training / eval 研究流水线。**核心目标是实验结论可信**：状态在仓库里，不在聊天里；实现者不判卷；验证写进结构。
设计依据：`Factory Missions`、`Kiro software factory`、`HumanLayer 12-factor / QRSPI`、`Steve Yegge Beads / Gas Town`、`Poteto 的信任倒金字塔`。
本仓库对所有未来实验通用；`experiments/exp-001-leak-scrub/` 是第一次端到端运行。

## ⚠️ 公开仓库铁律（先读这条）

**本仓库是 PUBLIC。以下内容永远不得提交：**
1. sealed / hidden 数据、评分器的隐藏测试、`truth` / `gold` 类文件、canary 字符串；
2. 任何密钥、token、私钥、`.env`；
3. 私人材料（用户的收藏全文、聊天、账号信息）。

只能提交这些数据的**位置说明与 sha256 引用**。`scripts/gate.py` 会在 diff 里查找 sealed/hidden 文件名模式和疑似密钥字符串（不会回显匹配到的值），提交前可跑 `python scripts/gate.py scan` 扫全仓库。
发现已提交：立即停止、通知 PL、轮换密钥——不要只靠删除，git 历史是公开的。

## 一句话工作方式

1. **账本是唯一真相**：队列 = GitHub Issues + labels；事件流 = `experiments/<exp_id>/ledger.jsonl`（追加式、hash 链）；工件 = `experiments/<exp_id>/` 里的文件。仓库里没有的事，视为没发生。
2. **消息只传指针**：bot 之间的消息只写 `exp=<id> issue=#<n> stage=<s> ref=<path>@<sha> ask=<动词>`，内容让对方自己读仓库。
3. **每个 stage 新鲜上下文**，只读工件，不读上一 stage 的对话。
4. **实现者不判卷**。"通过"只来自：`gate.py` 全绿 + Picky 的 `verdict.json` = go + Boyuan 的 G5。完成声明本身从不是信号。
5. **合同先于 spec**：`validation-contract.md` 在 design 和 spec 之前写，G2 冻结后改动必须经 G2 重审。
6. **只在难撤销的决定处找 Boyuan**，并给一页决策包。

## Stage 与 Gate

| Stage | 做什么 | 负责角色 | 出口条件（确定性） | Boyuan |
|---|---|---|---|---|
| discover | 日报/收藏 → discover issue | digest、researcher | issue 有来源和去重键 | — |
| triage | 分诊 S/M/L、值不值得做 | pl | 有 `size:`、一句话假设和 DoD 草稿 | **G0**：L 级大实验必须先讨论 |
| research | 只出事实（看不到目标） | code-reader | `brief.md` 存在，不含建议 | — |
| design | 合同 → design → spec | pm-fogg | `gate.py check --phase design` READY | **G2**（M/L） |
| implement | 每 feature 新会话，先测后码 | dev-friday | `gate.py check --phase implement` READY | — |
| verify | 黑盒复跑 + 轨迹审计 | picky | `verdict.json` = go | — |
| 修复循环 | no-go → fix issue | pl 路由 | ≤3 轮；第 3 轮触发 retrospective | 仅升级时 |
| release | 合并、tag、artifact 上仓 | pl | `gate.py check --phase release` READY | **G5** |
| monitor | 结论可复现/是否过期 | （后置） | — | — |
| learn | 纠正 → 检查 > 结构 > skill | pl（Picky 复核） | PR 合入 | 批准合并 |

任务分级：**S** 直接做；**M** 一页设计 + G2 + G5（exp-001 是 M）；**L** 先与 Boyuan 讨论（G0）。

**必须找 Boyuan 的事项**：G0 / G2 / G5；预算超限；新增凭证或权限；删除或覆盖账本与证据；把结果当结论引用。其余 stage 之间自动流转，不逐步请示。
**G2** 审：`design.md`（≤2 页）+ `validation-contract.md`，以及 sealed 划分和预算。通过后，PL 经 PR 向 main 追加 `g2_approved` 事件，用 `pins` 固定五个文件的 sha256。
**G5** 审：`decision-packet.md`（一页，含"没跑的检查"）。

## 角色

| 角色页 | bot | 定位 |
|---|---|---|
| [roles/pl.md](roles/pl.md) | PL | 编排、分诊、路由、Release、主持 Learn |
| [roles/pm-fogg.md](roles/pm-fogg.md) | PM-Fogg | Design：合同先于 spec |
| [roles/dev-friday.md](roles/dev-friday.md) | Dev-Friday | Implement：每 feature 新会话，只在 `exp/<id>` 分支 |
| [roles/picky.md](roles/picky.md) | Picky | Verify：独立验证，不同模型家族，只审不写 |
| [roles/code-reader.md](roles/code-reader.md) | 代码理解大师 | Research：只出事实 |
| [roles/researcher.md](roles/researcher.md) | 调研大师 | Discover 来源 / 深度调研 |
| [roles/digest.md](roles/digest.md) | 信息延展 | Discover 来源 / 每日收藏消化 |

每个角色页 ≤40 条指令；超过就删减，不要往里堆。

## 仓库布局

```
roles/            角色页（输入/输出/禁止/handoff 格式）
schemas/          handoff / verdict / ledger-event 的 JSON Schema
scripts/          ledger.py（追加+验证）、gate.py（确定性闸门）、witness.py（巡检，dry-run）
templates/        validation-contract / design / decision-packet 模板
experiments/<exp_id>/
  brief.md  design.md  validation-contract.md  spec.md  scope.json  budget.json
  handoff/  verdict.json  evidence/  decision-packet.md  learn.md  ledger.jsonl
tests/            pytest（含四项注入测试）
.github/ISSUE_TEMPLATE/stage-task.yml
```

## Labels（队列）

`exp:<exp_id>`、`stage:<discover|triage|research|design|implement|verify|release|monitor|learn>`、`owner:<bot>`、`status:<ready|claimed|blocked|done>`、`gate:<G0|G2|G5>`、`size:<S|M|L>`。
认领 = 把 `status:ready` 换成 `status:claimed` 并评论。

## 工具

```bash
# 账本：追加（唯一入口）与验证
python scripts/ledger.py append --ledger experiments/<exp>/ledger.jsonl --exp-id <exp> --stage design \
    --actor pl --event note --data '{"msg":"..."}' [--claim done --evidence <repo相对路径>]
python scripts/ledger.py verify experiments/<exp>/ledger.jsonl

# 闸门：对 HEAD 与受信 base（通常 origin/main）比较；READY 才退出 0
python scripts/gate.py check --exp experiments/<exp> --base origin/main --phase design|implement|release
python scripts/gate.py scan            # 全仓库扫 sealed/hidden 文件名与疑似密钥

# 巡检（dry-run：只报告，不发送任何东西）
python scripts/witness.py [--gh] [--json]

# 测试
pip install -r requirements-dev.txt && pytest
```

`gate.py` 的检查：`artifacts`（工件齐全且过 schema、合同每条断言有 Tool/Evidence、工作树干净）、`ledger_integrity`（hash 链 + 相对 base 只增不改）、`secrets_and_sealed`、`contract_frozen`（G2 pins，**从 base 的账本读取**，分支上伪造的 G2 事件无效）、`diff_scope`（只能改 `scope.json` 允许的路径；评分器/合同/scripts/schemas 等永远受保护）、`handoff_evidence`（每个 `done` 必须有 cmd、exit_code=0、日志文件与 sha256 吻合）、`budget`，最后是 `readiness`：**所有预期检查都已运行且通过**，而不是"目前没失败"。

## 已知限制（诚实声明）

- hash 链能**发现**账本被改，不能**阻止**；真正的防护依赖 `gate.py` 相对 base 的只增校验，以及权限隔离。
- 目前所有 bot 共用一台 box 和同一个 GitHub token；"agent 改不了审计轨迹"尚未由 host 强制。受限凭证（只能推 `exp/*`）待 Boyuan 决定；在此之前，靠 Modal 沙箱隔离和 `main` 的 ruleset（必须 PR）补强。
- `witness.py` 目前只是 dry-run，不发消息、不 nudge。
- `approved_by: boyuan` 由 PL 记录，不是密码学签名；`approval_ref` 必须能指向真实的批准记录。
- Beads / merge queue / 并行 Dev / Monitor 都故意没做，见设计提案的路线图。
