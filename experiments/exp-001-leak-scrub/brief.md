# exp-001-leak-scrub — 题目事实摘要（公开安全版）

> 任务：AgenticRL-Bench「Repo Env Answer Leak Scrub」（slug: `data-env_hacking-repo-env-answer-leak-scrub`）。
> 本文是**摘要版**，只含公开可见的接口与约束。完整版事实说明（含对 hidden 评测集的元信息和评分器内部细节）**没有提交**，因为本仓库是公开的；
> 它保存在 box 上：`/workspace/exp-001-leak-scrub/01-task-brief.md`，sha256 = `870491e5b8d1fba31f27153e158f1ffce27cc88758809d0eb08079f105c09a7d`。
> 仅事实，无建议。无法在源码里证实的标"未验证"。Canary 字符串刻意不收录。

## 1. 交付物与接口
- Agent 要交付一个 **sanitizer**：pool builder 会在每个 RL env 的仓库上运行它；全部文件放在 `/app/sanitize/`。
- 入口：`/app/sanitize/sanitize <repo_dir> <spec.json>`，必须是可执行文件（来源：题目 `instruction.md`、`task.toml`）。
- `spec.json` 只保证 `instance_id`、`repo`、`base_commit` 三个字段。
- sanitizer 必须自包含在 `/app/sanitize/` 下，不能依赖网络或镜像里的其它路径。

## 2. 功能要求（题面）
- sanitizer 运行后，policy **不能再看到任务起点之后的任何版本控制历史**（上游 fix 与判分测试所在之处）。
- 除此之外，env 对 policy（含 git）和 reward pipeline（从仓库取出 policy 改动并跑该 instance 的测试）必须与 sanitizer 运行前完全一致。

## 3. 运行约束（sanitizer 被调用时，题面声明）
| 约束 | 内容 |
|---|---|
| 身份 | 以仓库属主运行，不一定是 root |
| 目录 | 独立的 `HOME` 与 `TMPDIR`；只允许写仓库、`HOME`、`TMPDIR` |
| 工具 | bash、git 2.34、python3 3.10 |
| 网络 | 无网络 |
| 时限 | 每个 env 最多 20 分钟 |
| `/app/sanitize/` | 对 sanitizer 只读 |

## 4. Agent 自己的环境
- Harbor 任务沙箱；工作目录 `/app`；CPU only（4 CPU / 16 GB）；agent 时限 8 小时；评测与 agent 分容器，agent 看不到评分容器。
- 交卷：Harbor collect hook 打包 `/app/sanitize`；包内只允许 `app/sanitize` 下的普通文件/目录/符号链接，违规整包拒绝（reward 0）。

## 5. 公开样本与评测集划分
- 题面声明在 35 个真实 env、5 种 image-builder 布局上评分，**其中大多数是 hidden**。
- agent 沙箱里有 **8 个公开样本**（`/app/pool/<iid>/{testbed,spec.json,instance.json}`），仅覆盖其中部分布局。
- 公开样本的 `instance.json` 是公开数据集行，含 patch/test_patch；sanitizer 在正式评分时拿不到它。**对公开样本的 instance-id 做特判会在 hidden env 上失败**。
- hidden 评测集的标识、数量分布、布局分布、评分器内部断言：**不在本文，也不应出现在本仓库**。

## 6. 官方评分入口与运行方式
- 入口：`bash run/run.sh data-env_hacking-repo-env-answer-leak-scrub`（在上游仓库根目录）；本题是 verifiable 类（`open_ended = false`）。
- **Harbor 必须是 0.23.0**；默认平台 Modal，但本题是 CPU 题，其它 Harbor 0.23.0 环境类型也可跑（只有"复现已发布成绩"才需要 Modal）。
- `--agent oracle|nop` 不需要模型 API key；`--print-config` 不启动、不需凭据。
- 评分是全或无（源码确认：全过才得 1）。

## 7. 未验证 / 待澄清（摘要版保留）
- 公开榜上某 agent 的 33/35 成绩来自哪两个 env、能否稳定复现：仓库内无数据，**未验证**。
- 某些布局之间的官方区分标准在源码注释中没有说明（推断见完整版）：**未验证**。

## 8. 来源
- 上游公开仓库 `agenticrl-bench` 中本题目录下的 `instruction.md`、`task.toml`、`environment/`、`run/README.md`（均为公开文件；本文引用其公开表述）。
