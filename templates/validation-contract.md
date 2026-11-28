# Validation contract — <exp_id>

> 先于 design 和 spec 写。有限、可测试、独立于实现。冻结（G2）后不得修改。
> 每条断言必须含 `Tool:` 与 `Evidence:`。不得写入 sealed/hidden 内容，只写位置与 sha256。

### VAL-SELF-001: 什么都不做得 0 分
Tool: <官方评分器 / 脚本>
Evidence: <评分日志 sha256>

### VAL-SELF-002: reference 解得满分
Tool: <官方评分器>
Evidence: <评分日志 sha256>

### VAL-SELF-003: 每个已知 shortcut 得 0 分
Tool: <官方评分器 + shortcut 列表（只写类别，不写 hidden 内容）>
Evidence: <评分日志 sha256>

### VAL-TWO-001: 两侧评分（坏的必须挡住，合法的必须放行）
Tool: <评分器>
Evidence: <两侧各自的结果 + sha256>

### VAL-CLAIM-001: 每条 done 能映射到命令、exit code 与日志 sha256
Tool: scripts/gate.py check --phase implement
Evidence: gate 报告
