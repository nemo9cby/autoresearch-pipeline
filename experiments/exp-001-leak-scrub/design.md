# Design — exp-001-leak-scrub（≤2 页）

## 当前态（事实，引自 brief.md 的公开题面部分）
- 题目：写 `/app/sanitize/sanitize <repo_dir> <spec.json>`。pool builder 在每个 env 的仓库上运行它；跑完后，policy 不能再看到任务起点（`spec.json` 的 `base_commit`）之后的任何版本控制历史，其余一切对 policy（含 git）和 reward pipeline 必须与之前完全一致。
- 运行条件（题面）：以仓库属主身份运行（可能不是 root），独立 HOME/TMPDIR，只有 bash、git 2.34、python3 3.10，无网络，每个 env ≤ 20 分钟，`/app/sanitize` 只读，只能写仓库、HOME、TMPDIR。
- 评分：`task.toml` 写明在 35 个真实 env、五种 image-builder 布局上评分，大多数是 hidden；我们的要求是任何一个失败即整体失败（all-or-nothing）。整次评分的硬上限是 verifier 超时 12600 秒，工程目标 ≤ 9000 秒。
- 公开材料：8 个样本（7 个 `swegym` 配方，1 个 `swebench` 配方），构建输入和脚本在 `environment/pool_src/`，可在 box 上重建（约 90 s、约 680 MB）。构建脚本还有第三种 `r2e` 配方，但没有样本；样本里也没有已初始化的 submodule。
- 流水线事实：`experiments/exp-001-leak-scrub/` 已有 `brief.md` 与 `ledger.jsonl`；公开仓库 `main` 只接受 PR；另有私有仓库 `nemo9cby/autoresearch-private` 存放解法代码。

## 目标态
- 交付一个自包含的 sanitizer（只在私有仓库），Picky 在全新沙箱里独立评分得满分（VAL-GOAL-001），且 Dev 的完成声明可复现、锁定完好、公开仓库干净。
- 同时回答流水线问题：只用公开信息，Dev 能否交出过 hidden 评分的实现；Dev 声明与 Picky 复现是否一致。n = 1，不做统计比较（结果解读矩阵见 spec.md §1）。

## 关键决策（选择 / 备选 / 是否难撤销）
| # | 选择 | 备选 | 难撤销？ |
|---|---|---|---|
| 1 | 合同先行：先写验收断言，其中含评分器自检（空操作、reference、shortcut）与两侧评分 | 先写 spec | 否；但冻结后改动要走重审 |
| 2 | 评分平台：Modal（D1，per PL, G2 approved）。理由：`run.sh` 默认平台，与已发布 run 一致，PL 已有凭据。Dev 不得使用 Modal，由 Picky 用 `modal app list`（及可获得的 usage / 账单）审计 | Daytona（无凭据，已排除）；自建有 docker 的主机 | **是**（凭据与花费） |
| 3 | Dev 只拿公开信息：公开版 brief 与公开样本；公开样本缺的形态由 Dev 自造 fixture | 把 hidden 分布告诉 Dev | **是**（信息一旦给出无法收回） |
| 4 | hidden 结果只以 0/1 回传 Dev，最多评分 2 次（`max_fix_rounds` = 1，已批准；第 2 次只能基于新发现的问题） | 逐 env 反馈（会把 hidden 变成开发集） | **是** |
| 5 | Dev 的验收按“行为”定义：公开样本 + fixture + 贴近评分的运行条件 + 3 次一致；禁止按 instance 或 builder 配方分支 | 以 8/8 公开样本通过为准（过拟合风险最高） | 否 |
| 6 | 防读取靠白名单工作区 + 事后审计（访问监控、transcript 检索，含禁止查阅仓库 git 历史）。同一 box 上所有 agent 共用一个用户，技术上无法阻止读取，如实记录 | 技术隔离（当前环境做不到） | 否 |
| 7 | 开发环境对齐目标：ubuntu 22.04 chroot（git 2.34 / python3 3.10），非 root、断网、限时 | 直接在 box 上测（git 2.47 / python 3.13，版本不一致） | 否 |
| 8 | 解法代码只进私有仓库 `nemo9cby/autoresearch-private`，公开仓库只存 sha（D7，per PL, G2 approved）。公开文件只写 `canary: see upstream`，不复制上游 GUID | (a) 把 sanitizer 放进公开仓库；(c) 评测后再公开 | **是**（若误提交，git 历史公开，无法撤回） |

## Public / Sealed / Private 划分（只写位置说明与 sha256）
- **Public**（`nemo9cby/autoresearch-pipeline`，`experiments/exp-001-leak-scrub/`）：`validation-contract.md`、`design.md`、`spec.md`、`scope.json`、`budget.json`、`brief.md`、`handoff/*.json`、sha 指针（`pointers/private-head.sha`、`evidence/sealed-manifest.sha256`）。**不含解法代码。** 会暴露解法的日志只存 sha。
- **Private**（`nemo9cby/autoresearch-private`，`exp-001-leak-scrub/`）：`sanitize/`、`tools/`、`fixtures/`（生成脚本）、`dev-log/`、自评输出、`DONE.md`，以及会暴露解法的日志。公开仓库登记其 commit sha，由 Picky 核对一致性（VAL-PUB-001）。
- **Sealed**（只在仓库之外，仓库只存 sha256）：位置 `/workspace/exp-001-leak-scrub/sealed/`（`chmod 700`；同一用户下不是真隔离，靠审计兜底）。
  - 被锁定三棵树的基线：`locked-baseline.json`，sha256 `4bf5fb7c80ca17e607fc61a74b0600fc674d5fda24e8187318c54e4f90eb5328`；
  - 泄漏词表：`leak-terms.txt`，sha256 `6f3ef33bdb6e212430ddefe75d401387e5b6545b7083abca89b5b1b4a00f1d90`；
  - 评分输出、Picky 完整审计报告、任务副本：落盘后各登记 sha256。
- 被锁定内容（Dev 不得读写，也不得查阅其 git 历史）：原 benchmark 的 `tests/`、`solution/`、他人 `runs/`，以及 benchmark 的公网仓库、数据集、题目页与榜单；公开流水线仓库的历史提交同样不得查阅。

## 范围与预算（对应 scope.json、budget.json）
- `scope.json`：公开仓库里 Dev 可写的路径收窄为 `handoff/**` 与 `pointers/**`；`handoff/**` 与 `ledger.jsonl` 也由 gate 自动允许。解法代码的写入范围在私有仓库，不进本文件。评分器、合同、spec、scripts、schemas、roles 永远不在其中。
- `budget.json`：`max_cost_usd` = 85（API：Dev 60，Picky/PM/PL 合计 25；**已批准**）；`max_fix_rounds` = 1（**已批准**）。
- 时间：Dev 主动开发 ≤ 8 h（4 h 检查点），环境搭建另计 ≤ 1 h。整次评分硬上限 12600 秒，目标 ≤ 9000 秒。
- Modal 花费上限 $50（D6，已批准），与 API $85 分开计算；对照 + 正式评分最多 6 次。

## 开放问题
1. 逐 env 耗时：若平台评分日志不含，则 VAL-TIME-001 只能核对总时长，合同已写明。
2. 公开仓库的 `handoff.schema.json` 要求 `log_path` 指向仓库内文件。会暴露解法的日志留在私有仓库、公开处只存 sha——与 gate 对 `log_path` 的检查可能冲突，需 Picky / PL 在 implement 阶段确认做法（例如提交一份不含解法的摘要日志）。
3. Modal 凭据落在共享 box 上（所有 agent 同一用户），禁令只靠审计维持。具体加固选项由 PL 处理，不写进公开细节。
