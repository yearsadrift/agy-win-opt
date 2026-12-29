# 活动接力单（已归档）：阶段 4.5+5 独立复核与真实宿主实装演练

## 1. 机器状态

- 来源会话 ID：`da03cda9-03d5-4ea6-a660-5f6029af89a7`
- 更新时间（UTC）：`2026-12-29T14:20:00Z`（收口归档：`2026-12-29T14:28:00Z`）
- 工作区与版本：`D:\Agent\agy-win-opt` · `v0.1.0` · `sourceSha256=041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`
- 活动事务 / 写锁 / 子代理状态：无活动 Codex/子代理任务；`.sandbox` 为空；归档时真实宿主已处于生产 `ACTIVE` 态（当前活动事务 `c48cbee59d8643c5a27b95d231d4d090`），PowerShell 7 `$PROFILE` 仍不存在
- 热基线指针：[HANDOFF.md](../../../HANDOFF.md)

## 2. 完成条件（Done Criteria）

- [x] 独立静态与类型门禁通过：`tests/static.py`、隔离 `ruff`、隔离 `mypy`（exit `0`）
- [x] 独立全量回归通过：`tests/suite.py --report`（**156/156 PASS**，`0` fail / `0` error / `0` skip）与 `benchmarks/stage4_verify.py`（**8/8 PASS**）
- [x] 真实宿主只读预检通过：`Doctor.ps1 -HostTarget -Quick`、`Verify.ps1 -HostTarget`（`Empty`）、`Plan.ps1 -HostTarget`（`EMPTY`，36 项创建，指纹匹配）
- [x] 真实宿主实装 + 跨项目运行通过：`Apply.ps1 -HostTarget` → `Verify.ps1 -HostTarget`（`PASS / ACTIVE`）→ `Doctor.ps1 -HostTarget`（`PASS`）→ 在独立外部临时项目调用已安装 `AgyWin\releases\<sha256>\agywin.py --workspace <ext>` 完成 `doctor`/`inspect`/`run`/`show`，确认日志落入 `AgyWin\runs` 且发行目录零漂移（`Verify` 仍 `PASS`）
- [x] 真机回滚与重装闭环通过：`Rollback.ps1 -HostTarget -TransactionId <tx>` 回到 `EMPTY` 且宿主非受管配置零变化 → 重新 `Plan` + `Apply` 落盘生产态 → `Verify`（`PASS / ACTIVE`）与 `Doctor`（`PASS`）
- [x] 真机 `agy` 轻量实装冒烟验证通过：确认 `agy` CLI 识别已安装的 `agy-windows` 规则与 `/agy-windows` 技能（不破坏既有插件/MCP/配置）
- [x] 收口归档完成：更新 `HANDOFF.md`、追加 [CHANGELOG.md](../CHANGELOG.md)、将本文件归档至 `docs/archive/relays/20261229-stage5-verify-deploy.md` 并删除活动接力单，复跑 `tests/static.py` 与 `Check-HandoffBudget.ps1`（exit `0`）

## 3. 已验证进展（仅填实测证据）

- 阶段 1–3 与两轮全面加固（清零独立审计 5 P0 + 13 P1 + 6 P2）已在来源会话独立复验通过（151/151）。
- [阶段 4 实证评测](../../stage4-eval.md)（50 次真实 `agy` 消融 + `A01–A12`）已完成落盘，离线校验 `stage4_verify.py` 8/8 通过。
- 阶段 4.5 文案收敛（规则 159/160 tokens、Skill 模板 765/1,200、渲染 806/1,200、常驻 239/300）及阶段 5 `-HostTarget` 引擎（新增 `tests/test_host.py` 5 项）已在本窗口完成全部独立门禁复跑与真机实装闭环。
- 独立复跑与真机验证实测结果（会话 `c8c7e732-1dfe-4314-93d4-ef0eca3b1ff8`）：
  - 离线门禁：`tests/static.py`（exit `0`，136 矩阵编号）、`ruff`（exit `0`）、`mypy`（13 模块 exit `0`）、`tests/suite.py --report`（**156/156**，`221.648 s`，0 fail / 0 error / 0 skip）、`benchmarks/stage4_verify.py`（**8/8**，exit `0`）。
  - 宿主预检：`Doctor -HostTarget -Quick`（`PASS / EMPTY`）、`Verify -HostTarget`（`Empty`）、`Plan -HostTarget`（`EMPTY`，36 项创建，`planId=77461ac3205052861100332833391617706c0852d965a6546b067402bc2bd127`）。
  - 实装与跨项目运行：首笔实装事务 `002c9627119e45cb9b98350c73f57b7f`（`PASS / ACTIVE`）；外部中文方括号临时目录验证 `doctor`/`inspect`/`read`/`run --mode diagnostic`/`show` 与跨项目隔离（rc `125`），日志写入 `AgyWin\runs\78e5ba3a2e6d4a7cbb0c281767daeffa`，发行目录 27 个文件 0 漂移。
  - 真机回滚与重装：回滚 `002c9627119e45cb9b98350c73f57b7f` 回到 `EMPTY`，38 项非受管配置与 `$PROFILE` 零变化（`remote_plugin_sync_state.json` 仅于实装前由 Antigravity 后台同步更新）；重装事务 `c48cbee59d8643c5a27b95d231d4d090` 达到 `PASS / ACTIVE`，幂等 `Apply` 返回 `NoChange`。
  - `agy` 1.6.5 冒烟：两次 `--no-server --model gemini-4-hydrogen-low --effort low --print` 均 `SUCCESS`（0 工具调用），确认常驻规则 `agy-windows.md` 与 `/agy-windows`（绑定指纹 `041b758f55f5`）生效，既有 2 插件与 2 MCP 服务完好。

## 4. 下一步可执行清单（已全部完成）

1. `[P0]` **独立复核工作区全部门禁（零 Codex 消耗）**：已完成并全部通过。
2. `[P0]` **记录宿主前置基线并执行实机部署**：已完成（按 [transactions.md](../../transactions.md) 落盘首笔事务 `002c9627119e45cb9b98350c73f57b7f`）。
3. `[P0]` **已安装发行版跨项目运行验证**：已完成并确认发行目录零漂移。
4. `[P0]` **真机回滚演练与最终实装**：已完成回滚至 `EMPTY` 与最终生产实装（活动事务 `c48cbee59d8643c5a27b95d231d4d090`）。
5. `[P1]` **实装后 `agy` 轻量冒烟验证**：已完成（`agy` 1.6.5 两次最小 `--print` 冒烟通过，插件与 MCP 完好）。
6. `[P0]` **收口与归档**：已完成 `HANDOFF.md` 更新、`CHANGELOG.md` 追加、本接力单归档及双静态门禁复验。

## 5. 已排除假设与硬性约束

- **不立项 Go 编译版（B6）、不启用默认 Hook（B7）、不建常驻服务/新 MCP** — 阶段 4 实测自然采用率与 720 ms 插件 Hook 开销已证伪优先投入价值；仅在未来实装后出现可复现性能瓶颈时重评。
- **不改系统 ACP=936、不改全局 PATH/环境变量、不改全局 PowerShell 7 Profile、不改用户 `.gitconfig`** — 零全局污染架构红线；人类交互 UTF-8 使用独立 [HumanUtf8.ps1](../../../management/HumanUtf8.ps1)。
- **严格隔离禁区** — 严禁读取或引用旧项目工作区与旧暂存目录，除非用户明确要求恢复旧项目否则绝不触碰。
- **只做 Antigravity（`agy`）** — 不扩展到其他 AI Agent；全程本窗口本地执行，零 Codex 额度消耗。
