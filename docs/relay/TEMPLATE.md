# 活动接力单模板（ACTIVE_RELAY）

> 复制本模板为 `docs/relay/ACTIVE_RELAY.md` 后填写，限 `≤ 8 KB / ≤ 150 行`（UTF-8 无 BOM + LF）。任务闭环后移至 `docs/archive/relays/YYYYMMDD-<topic>.md` 并删除活动接力单。

## 1. 机器状态

- 来源会话 ID：`<conversation-id>`
- 更新时间（UTC）：`YYYY-MM-DDTHH:MM:SSZ`
- 工作区与版本：`D:\Agent\agy-win-opt` · `v0.1.0` · `sourceSha256=<sha256>`
- 活动事务 / 写锁 / 子代理状态：无活动写入进程；无未提交事务
- 热基线指针：[HANDOFF.md](../../HANDOFF.md)

## 2. 完成条件（Done Criteria）

- [ ] 静态门禁通过：`& 'E:\c6_python\python.exe' -I -B -S -X utf8 .\tests\static.py`（exit `0`）
- [ ] 测试套件通过：`& 'E:\c6_python\python.exe' -I -B -S -X utf8 .\tests\suite.py --report`（`0` fail / `0` error）
- [ ] 交接预算门禁通过：`Check-HandoffBudget.ps1 -WorkspaceRoot 'D:\Agent\agy-win-opt'`（exit `0`）
- [ ] 本阶段专项验收项：`<填写精确命令与预期输出>`

## 3. 已验证进展（仅填实测证据）

- `<命令或文件>`：`<实测结果与时间戳>`

## 4. 下一步可执行清单

1. `[P0] <path:line>` — 根因：`<简述>`；最小改动：`<动作>`；验证：`<命令>`。
2. 收口动作：更新 `HANDOFF.md`、追加 `docs/archive/CHANGELOG.md`、归档并删除 `docs/relay/ACTIVE_RELAY.md`。

## 5. 已排除假设（附适用边界）

- `<假设>` — 排除依据：`<实测事实>`；适用条件：`<环境边界>`。
