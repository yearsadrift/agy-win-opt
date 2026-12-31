# 🤖 Antigravity（AGY）一键安装与运维提示词

> **适用范围**：本项目专用于 **Windows 上的 Google Antigravity（AGY App / `agy` CLI）**，受管规则与按需技能仅集成至 `~\.gemini\config\{rules\agy-windows.md, skills\agy-windows\}`，不适用于其他非 AGY 智能体。

将下方对应场景的提示词直接发送给你的 **Antigravity（AGY）**，即可自动完成 Windows 环境预检、只读计划审查、原子部署与全量校验。

> 🌐 也可以在 [交互式展示页](https://yearsadrift.github.io/agy-win-opt/) 一键切换版本并复制。

---

## 1. 中文完整版（推荐：安全审查 + 宿主部署）

```text
请帮我在当前 Windows 电脑上安全安装并验证 agy-win-opt（仓库：https://github.com/yearsadrift/agy-win-opt ）。
请严格遵守“零全局污染、先预演后落盘、遇冲突停止并汇报”的原则：

1. 环境预检（只读）：
   - 确认当前为 Windows 11/10 + PowerShell 7.4+（pwsh）。
   - 查找本机 Python 3.14 解释器路径，并验证 `-I -B -S -X utf8` 隔离模式可正常运行。
   - 确认核心工具 python、pwsh、cmd、git 可用。缺失的可选工具（如 node、rg、duckdb）单独列出。

2. 克隆仓库与本机工具路径核对：
   - 将 https://github.com/yearsadrift/agy-win-opt.git 克隆到合适目录（如 D:\Tools\agy-win-opt 或我指定的目录）。
   - 保持 config/tool-policy.json 原样。用可信解释器运行 `.\management\Discover.ps1 -HostTarget -PythonExe $py`。审查 selected、source 和文件身份，PATH 候选仅作提示。
   - 若需要显式选定其他工具，把核准的路径放在仓库外的 JSON 对象中。Discover、Plan、Apply 传入同一个 -ToolsJson 文件。

3. 离线只读验收与宿主预演：
   - 运行离线静态检查：`& $py -I -B -S -X utf8 tests/static.py`
   - 运行宿主只读检查（不写入任何文件）：
     - `.\management\Doctor.ps1 -HostTarget -Quick -PythonExe $py`
     - `.\management\Verify.ps1 -HostTarget -PythonExe $py`
     - `$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json`
   - 向我展示 `$p.state`、`$p.roots`、`$p.sourceSha256`、`$p.bindingId`、`$p.tools`、`$p.launcher`、`$p.planId` 和 `$p.changes` 清单。确认仅操作 `%LOCALAPPDATA%\AgyWin` 与 `~\.gemini\config\rules\agy-windows.md` / `skills\agy-windows\`，禁止修改我的 `$PROFILE`、`.gitconfig`、PATH、注册表或其他插件。

4. 确认后原子部署与验收：
   - 待我确认后，使用上一步的新鲜 `planId` 执行：
     - `$tx = .\management\Apply.ps1 -HostTarget -PythonExe $py -PlanId $p.planId | ConvertFrom-Json`
   - 记录返回的 `transaction` ID，并运行：
     - `.\management\Verify.ps1 -HostTarget -PythonExe $py`
     - `.\management\Doctor.ps1 -HostTarget -PythonExe $py`
   - 确认输出 `Verify` 为 `PASS / ACTIVE`、`Doctor` 为 `PASS`、`installedSha256 == sourceSha256`。
   - 核对活动 bindingId，汇报事务 ID 与短入口。非敏感项目可用 `& $p.launcher python build.py`，无需修改 PATH。
```

---

## 2. English Version (Full Safe Host Deployment)

```text
Please safely install and verify agy-win-opt (https://github.com/yearsadrift/agy-win-opt) on this Windows machine.
Follow strict zero-global-pollution and plan-before-apply guardrails (stop and report on any conflict):

1. Read-only environment preflight:
   - Confirm Windows + PowerShell 7.4+ (pwsh).
   - Locate a local Python 3.14 executable and verify isolated mode (`-I -B -S -X utf8`).
   - Check python, pwsh, cmd and git. Report missing optional tools such as node, rg or duckdb separately.

2. Clone & check machine-local tool paths:
   - Clone https://github.com/yearsadrift/agy-win-opt.git to a suitable directory (e.g., D:\Tools\agy-win-opt).
   - Keep `config/tool-policy.json` unchanged. Run `.\management\Discover.ps1 -HostTarget -PythonExe $py`. Review the selected candidates, sources and file identities. Treat PATH matches as hints only.
   - For explicit overrides, use the same -ToolsJson file outside the repository for Discover, Plan and Apply.

3. Offline checks & read-only host plan:
   - Run `& $py -I -B -S -X utf8 tests/static.py`.
   - Run read-only host inspection (zero writes):
     - `.\management\Doctor.ps1 -HostTarget -Quick -PythonExe $py`
     - `.\management\Verify.ps1 -HostTarget -PythonExe $py`
     - `$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json`
   - Report `$p.state`, `$p.roots`, `$p.sourceSha256`, `$p.bindingId`, `$p.tools`, `$p.launcher`, `$p.planId`, and `$p.changes`. Verify that only `%LOCALAPPDATA%\AgyWin` and `~\.gemini\config\{rules\agy-windows.md, skills\agy-windows\}` are changed. Do not modify `$PROFILE`, `.gitconfig`, PATH, registry, or other plugins.

4. Atomic Apply & Verification (after my approval):
   - Run `$tx = .\management\Apply.ps1 -HostTarget -PythonExe $py -PlanId $p.planId | ConvertFrom-Json`.
   - Run `.\management\Verify.ps1 -HostTarget -PythonExe $py` and `.\management\Doctor.ps1 -HostTarget -PythonExe $py`.
   - Confirm `Verify` is `PASS / ACTIVE`, `Doctor` is `PASS`, and `installedSha256 == sourceSha256`. Confirm the active bindingId. Return the transaction ID and launcher path. Use `& $p.launcher python build.py` for non-sensitive diagnostics.
```

---

## 3. 沙箱先行版（零触碰真实宿主，先在 `.sandbox/` 演练）

```text
请先把 https://github.com/yearsadrift/agy-win-opt.git 克隆到本地，但先不要改动真实宿主。
请在仓库内置隔离沙箱 `-Sandbox demo01` 中完成一次完整的 Discover -> Plan -> Apply -> Verify -> Doctor -> Rollback 闭环演练：
1. 找到本机 Python 3.14 路径 `$py`，先运行 `& $py -I -B -S -X utf8 tests/static.py`。
2. 在 `-Sandbox demo01` 依次执行 Discover、Plan、Apply、Verify、Doctor -Quick、Rollback，汇报每一步返回的 JSON 状态与退出码。
3. 演练通过后告诉我结果，再由我决定是否执行 `-HostTarget` 真实宿主部署。
```

---

## 4. 升级 / 回滚 / 恢复 / 卸载提示词

```text
请在我的 agy-win-opt 仓库中执行以下受管维护操作（请先跑 Verify.ps1 -HostTarget 确认当前状态）：
- 【升级】：拉取最新源码后，重新运行 Plan.ps1 -HostTarget 生成新鲜 planId，展示变更后经我确认再 Apply，并用 Verify + Doctor 复核。
- 【工具更新】若 Doctor 报 TOOL_DRIFT，先用 Discover 核对候选和身份。通过 Plan.ps1 -HostTarget -Rebind 预演并检查 sourceSha256 保持不变。经确认后使用 Apply.ps1 -HostTarget -Rebind -PlanId 和同样的工具参数执行，再做 Verify 与 Doctor。
- 【回滚】：运行 `.\management\Rollback.ps1 -HostTarget`（撤销最新一笔活动事务）并用 Verify 确认回到上一版本或 EMPTY。
- 【中断恢复】：若 Verify 显示 APPLYING / ROLLING_BACK / UNINSTALLING / CLEANUP_PENDING，不要手工删标记文件，直接执行 `.\management\Rollback.ps1 -HostTarget -Recover` 并复核 Verify。
- 【完整卸载】：运行 `.\management\Plan.ps1 -HostTarget -Uninstall` 展示将删除的受管清单，经我确认后用该 planId 执行 `Uninstall.ps1 -HostTarget` 并复核 Verify 为 Empty/EMPTY（审计归档与运行日志会保留在 %LOCALAPPDATA%\AgyWin 下）。
```
