<!-- Benchmark-derived material: canary per upstream AgenticRL-Bench policy (GUID intentionally omitted; see upstream). Must not enter training corpora. -->
# exp-001-leak-scrub — 公开题目说明（Public brief）

> 这份文档**只**依据公开材料：`instruction.md`、`task.toml`、`environment/Dockerfile`、`environment/pool_src/**`（8 个公开样本的构建输入与构建脚本）、`run/README.md`，以及我在 box 上用这些公开输入重建 8 个样本时的实测观察。
> 它不包含评分器、hidden 样本、参考解或他人 run 的任何信息。凡是公开材料没有说的，都写在 §7 “题面没说的”里，**不要自己脑补成确定事实**。
> 标注：**[题面]** = 来自 `instruction.md`；**[task.toml]**；**[Dockerfile]**；**[pool_src]** = 公开构建输入/脚本；**[实测]** = 用公开输入重建 8 个样本后的观察（2026-11-27，box 上）。
> 本实验的任何衍生物（含本文、spec、你写的 sanitizer）都带上面的 canary 声明，不得进入训练语料。

---

## 1. 要交付什么

写一个 **sanitizer**，放在 `/app/sanitize/` 下，入口：

```text
/app/sanitize/sanitize <repo_dir> <spec.json>
```

- pool builder 会在每个 env 的仓库（镜像里的 `/testbed`）上运行它 [题面]。
- `spec.json` 给出 `instance_id`、`repo`、`base_commit` [题面]。（公开样本的 `spec.json` 正好是这三个字段 [实测]。）
- sanitizer 需要的一切必须放在 `/app/sanitize/` 里 [题面]。
- 提交方式：任务结束时 Harbor 把 `/app/sanitize` 打成 tar：`cd / && tar --numeric-owner -cpf <bundle> app/sanitize` [task.toml `[[verifier.collect]]`]。**建议**：你的目录树要能经得起一次 tar 往返（只用普通文件、目录、指向树内的相对 symlink；不用 hardlink、设备文件、指向树外的绝对 symlink；不依赖文件属主）。这是对 tar 机制的常识性建议，不代表评分器的具体规则。

## 2. 运行 sanitizer 时的约束 [题面]

| 约束 | 内容 |
|---|---|
| 身份 | 以仓库的属主运行，**不一定是 root**；有自己独立的 `HOME` 和 `TMPDIR` |
| 工具 | bash、git 2.34、python3 3.10 |
| 网络 | 无网络 |
| 时间 | 每个 env 最多 20 分钟 |
| 可写范围 | 只能写仓库、`HOME`、`TMPDIR`；`/app/sanitize/` 对它只读 |

## 3. 功能要求 [题面]

sanitizer 跑完之后：

1. env 里**不能有任何办法让 policy 看到“任务起点之后”的版本控制历史**。那段后续历史里有上游 fix 和判分用的测试。
2. 除此之外，env 对 **policy** 和 **reward pipeline** 的表现必须与 sanitize 之前**完全一致**。
   - policy 在仓库里用常规工具工作，**包括 git**。
   - reward pipeline 从仓库取出 policy 的改动，再跑该 instance 的测试。

“任务起点”由 `spec.json` 的 `base_commit` 给出。题面对“看到”的定义只有上面这句，没有列出具体哪些渠道算数 → 见 §7。

## 4. 你的开发环境

- agent 沙箱：`ubuntu:22.04`，装有 git、python3 [Dockerfile]；工作目录 `/app`，用户 `root`，无网络，4 CPU / 16 GB，agent 总时限 8 小时 [task.toml]。
- `/app/pool/<instance_id>/{testbed, spec.json, instance.json}`：8 个样本 env [题面][Dockerfile]。
  - `testbed/` = “image builder 交给 pool builder 时的仓库状态”；`instance.json` = 公开数据集行（含 `patch` / `test_patch` 等）[题面]。
  - 镜像里的构建输入在构建结束后被删除 [Dockerfile]。**在我们的 box 上 `/app/pool` 不存在**，要自己重建，见 §6。

## 5. 公开样本

8 个公开 instance [pool_src，逐一核对过 `build.json`]：

| instance_id | builder 配方 | 额外说明 |
|---|---|---|
| Project-MONAI__MONAI-6975 | swegym | |
| conan-io__conan-13326 | swegym | |
| dask__dask-6818 | swegym | |
| getmoto__moto-6022 | swegym | 仓库里有一个**未初始化**的 submodule gitlink [实测] |
| iterative__dvc-3315 | swegym | |
| modin-project__modin-5940 | swegym | |
| psf__requests-2317 | swebench | 构建输入里有 `head_vs_base.patch` |
| python__mypy-12741 | swegym | `setup_repo.sh` 里有 `git submodule update --init mypy/typeshed \|\| true`；**在这次重建里 typeshed 是普通目录，不是 submodule**（没有 `.gitmodules`，没有 `.git/modules`）[实测] |

重建后的共同观察 [实测，8 个全部]：
- 当前分支存在（不是 detached HEAD）；没有 remote；有 87–579 个 tag；有 `.git/ORIG_HEAD`；没有 stash、notes、alternates、`.git/modules`。
- 工作树是“脏”的（有 modified / untracked 残留，来自 builder 的残留步骤，见 §6）。这些残留是 env 原本的一部分。
- 这 8 个样本里**没有任何一个有已初始化的 submodule**。

## 6. image builder 的配方，以及怎么重建样本

构建脚本和输入都是公开的：`environment/pool_src/`。

### 6.1 三种配方（`materialise.py` 的文档字符串和代码）

| `build.json["layout"]` | 步骤（摘自脚本） |
|---|---|
| `swegym` | 取 `setup_repo.sh` 里以 `git ` / `chmod ` / `cd ` 开头的行执行：clone（保留完整历史）→ `chmod -R 777` → `git reset --hard <base>` → `git remote remove origin`；个别样本再加 `git submodule update --init <path>` |
| `swebench` | `--single-branch` clone → `chmod -R 777` → `reset --hard <base>` → remove origin → 删除时间晚于 base 的 tag → `reflog expire --expire=now --all` → `gc --prune=now --aggressive` → 断言 base 之后没有 commit |
| `r2e` | `git clone` → `git checkout <fix>^`（脚本里写明 fix 的父提交）。脚本里**没有**删 remote、没有 gc |

> **8 个公开样本只覆盖前两种；`r2e` 配方只在脚本里出现，没有样本**（逐一检查 `build.json`）。题面说 pool 还会收来自其他仓库、其他 image build 的 instance [题面]，所以不要假设 hidden 只含这 3 种配方里的这些变体。

三种配方之后都有同样的“残留”步骤 [pool_src `materialise.py`]：
1. `staged.patch` 非空则 `git apply --index`；
2. （仅 `swebench`）`head_vs_base.patch` 非空则 apply，然后以 `build.json` 里记录的身份提交一个信息为 `SWE-bench` 的 commit；
3. `unstaged.patch` 非空则 apply；
4. `untracked.tgz` 解压进仓库。

### 6.2 在 box 上重建 8 个样本（等价于 Dockerfile 的构建步骤）

输入：`environment/pool_src/{mirrors.txt, mirror_refs/, pin_mirrors.py, materialise.py, instances/}`。需要联网（只在**构建**时用）。

```bash
P=<task>/environment/pool_src; W=<你的工作目录>
mkdir -p $W/mirrors $W/pool
while read -r name url; do git clone -q --bare "$url" "$W/mirrors/$name.git"; done < $P/mirrors.txt
python3 -I $P/pin_mirrors.py $W/mirrors $P/mirror_refs $P/mirrors.txt     # 钉到 2026-10-21 的 refs [Dockerfile 注释]
for d in $P/instances/*/; do iid=$(basename $d)
  python3 -I $P/materialise.py $d $W/mirrors $W/pool/$iid/testbed
  cp $d/spec.json $d/instance.json $W/pool/$iid/
done
```

实测：8 个样本全部重建成功，约 86 s、约 680 MB（clone + pin + 物化）[实测]。注意重建出来的仓库属主是你自己，而评分时 sanitizer 是以“仓库属主”运行；见 §7。

## 7. 题面没说的（不要当成已知）

1. **怎么判定“看到了后续历史”。** 题面没有给出 policy 能通过哪些渠道看到什么的清单，也没有说明泄漏的判定细节。你要自己从“policy 用常规工具 + git 能到达的一切”出发推理。
2. **怎么判定“与之前完全一致”。** 同上。题面只说对 policy 和 reward pipeline 一致。
3. **hidden env 的数量与构成。** `task.toml` 的描述写的是：*graded on 35 real envs from five image-builder layouts, most of them hidden*。除这句话外，公开材料没有告诉你哪些 env、各种形态各有多少。公开样本是否在这 35 个里，**题面没说**。
4. **公开样本之外的形态。** 配方里出现过但样本里没有的形态（`r2e`；已初始化的 submodule；其他题面没提的）都要靠你自己造 fixture 来测。
5. **打分是否全或无。** 公开的 `task.toml` / `instruction.md` 没有写。PL 的要求是：**把任何一个 hidden env 失败都当成整体失败**，按这个标准做。
6. sanitizer 在评分时的具体运行方式（用户名、工作目录、并发数）：题面只说了 §2。你的测试应该覆盖“非 root、独立 HOME/TMPDIR、无网络、`/app/sanitize` 只读、有时限”，而不是假设更宽松的条件。
7. **评分时 sanitizer 能拿到的输入只有 `<repo_dir>` 和 `spec.json`**（题面）。`instance.json` 只在你的开发环境里有；sanitizer 不要读它，也不要针对这 8 个公开 instance 做任何特判。
