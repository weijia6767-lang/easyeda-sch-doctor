---
name: easyeda-sch-doctor
description: >-
  Audit and safely self-heal JLCEDA Pro / EasyEDA Pro (.eprj3) schematics
  using deterministic .esch2 parsing, JLCEDA CLI DRC/netlist checks, and a
  strict netlist-equivalence gate with automatic rollback. Use when reviewing
  AI-generated schematics, eliminating redundant ONENETNAME warnings, fixing
  inverted GND/Power flags, aligning off-grid net labels, or verifying
  MISSFOOTPRINT and dangling-net safety boundaries.
---

# EasyEDA Schematic Doctor (`easyeda-sch-doctor`)

本 Skill 指导 AI Agent（如 Google Antigravity、Claude Code 等）对嘉立创 EDA 专业版 `.eprj3` 工程执行**“原理图规范体检 → 分级决策 → 网表门禁保护下的安全自愈 → 闭环复验”**。

## 核心安全红线

1. **禁止盲修电气结构**：遇到 `MISSING_FOOTPRINT_OR_DEVICE`（`MISSFOOTPRINT` / `MISSDEVICE`）、`SINGLE_PIN_NET_OR_DANGLING`（真断线/单脚网络）或器件重叠，必须归类为人工处理项并输出排查建议，严禁擅自删除器件或改接引脚。
2. **禁止调用 `SCH_SourcePrimitiveComponent.update` 移动现有器件**：在 `4.1.128` 中该接口可能清空 `Device`/`Footprint` 属性；应使用本工具的 `.esch2` 无损修改或 `SCH_SourcePin.setNoConnect` 显式标记 NC。
3. **网表等价强制门禁**：任何自动修复前后必须通过 `Protel2` 网表一致性校验与 `lceda-pro format validate`；任一失败立即回滚。

## 标准工作流

### 1. 运行原理图规范体检
```bash
python cli.py audit "<工程路径或.eprj3文件>" --out-json work/audit.json --out-md work/audit.md
```
- 若本机未打开嘉立创 EDA 客户端，可先加 `--static-only` 跑静态诊断；正式验收务必去掉 `--static-only` 以联合运行 `SCH_Drc`、`SCH_Netlist` 与 `format validate`。

### 2. 分级决策（AI Agent 核心环节）
读取 `work/audit.json`：
- **可自动安全修复项（`auto_fixable: true`）**：
  - `REDUNDANT_WIRE_NET`：删除已接电源/地符号导线上的冗余 `NET` 属性，消除 `ONENETNAME` 与蓝字叠字。
  - `INVERTED_NET_FLAG`：将 180° 倒置的 `GND` / `Power` 符号恢复为标准朝向 `0°`。
  - `NET_LABEL_OFF_GRID` / `LABEL_PIN_OVERLAP`：将网络标签对齐到 5mil 网格并避让引脚端。
- **须拒绝盲修的人工项（`auto_fixable: false`）**：
  - `MISSING_FOOTPRINT_OR_DEVICE`、`SINGLE_PIN_NET_OR_DANGLING` 等写入最终报告，明确提醒工程师手动核查。

### 3. 在网表门禁保护下执行修复（或运行 Agent 决策闭环）
- **宿主模式**（由 Google Antigravity 等当前 Agent 直接编排）：
  ```bash
  python cli.py agent "<工程路径或.eprj3文件>" --mode host --apply --out-json work/agent_result.json
  ```
- **API 模式**（接入任意 OpenAI 兼容大模型，用于多模型验证）：
  ```bash
  python cli.py agent "<工程路径或.eprj3文件>" --mode api --provider-name deepseek --base-url https://api.deepseek.com/v1 --model deepseek-chat --api-key-env DEEPSEEK_API_KEY --apply
  ```

### 4. 一键复现全部 3 个官方测试案例
```bash
python cli.py verify-cases --cases-dir examples --work-dir work/verify
```
确认输出结果中：
- `netlist_gate.equivalent == true`（Case 1 与 Case 2）
- `format_validate` `error == 0`
- Case 1 与 Case 2 的可自动修规范告警清零
- Case 3 拒绝盲修并完整保留人工故障告警
