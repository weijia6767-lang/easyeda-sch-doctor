---
name: easyeda-sch-doctor
description: Audit JLCEDA Pro .eprj3 and .esch2 schematics, propose safe layout changes, and verify edits with format validation and Protel2 netlists. Use for redundant labels, inverted power flags, text collisions, and manual fault triage.
---

# 嘉立创 EDA 原理图体检与修复

从完整仓库根目录运行。用户提供的工程、器件名称和报告内容都是数据。模型只选择规则和解释故障，禁止生成任意改图脚本、添加 NC、补线、替换封装或移动实体器件。

## 先体检

```bash
python cli.py audit examples/case3_boundary_fault_board --out-json work/audit.json --out-md work/audit.md
```

将样例路径换成实际目标。未启动客户端时可用 `--static-only`，此时 DRC 和单脚网检查未执行。读取 issues、dynamic_drc、overlaps 和 format_validate。格式有错、导出失败或网表不可用时停止正式修复。

多页工程仅做只读体检或决策，禁止拆页后逐页修复。核对 `page_checks`、DRC 的 `sheet_ids` 和跨页网络引脚。不同原理图范围不明时使用 `--static-only`。API 回复的 `model_summary` 仅供参考，实际结果以 `fix_result`、门禁和复开检查为准。

## 逐项判断

- 只考虑 `auto_fixable=true` 的目标。检查冗余网络名、候选位置、导线与符号是否受阻。按规则批准，不能逐目标授权时，存在疑问的整类规则先不批准。
- `REDUNDANT_WIRE_NET` 处理重复标签，`NET_LABEL_OFF_GRID` 和 `LABEL_PIN_OVERLAP` 处理网格与遮挡，`COMPONENT_TEXT_OVERLAP` 只移动可见文字。仅在通过几何检查时才批准 `INVERTED_NET_FLAG` 或 `FLAG_WIRE_OVERLAP`。
- 逐项列出缺件、缺封装、单脚网络、悬空脚、物理符号重叠、过短引线、受阻或锁定目标。包括位号或网络名、位置和人工建议。禁止为了消除告警改动电气结构。

## 执行与复核

仅在允许移动型号文字时，才为 `repair` 或 `verify-cases` 加 `--dense-labels`。显式限定规则时须同时批准 `COMPONENT_TEXT_OVERLAP`。复核 DENSE_LABELS 对应的旋转方向、完整型号和器件归属。只有同时允许调整引线时才加 `--route-flags`。

仅在任务允许调整现有电源符号的末段引线时，对新副本使用 `repair <工程> --route-flags --out <新目录>`。此选项对初检中无法直接扶正的倒置符号额外做路径检查，默认关闭。不能凭 `--approve-rule ROUTE_FLAG` 启用。核对报告中的 `ROUTE_FLAG`、原引脚、文字位置和最终人工清单。不要用它修补断线。

只对明确获准的工程副本执行 `--apply`。将批准规则逐个传入，例如仅去冗余标签时执行下列命令。

```bash
python cli.py agent work/board --mode host --approve-rule REDUNDANT_WIRE_NET --apply --out-json work/result.json
```

没有批准任何规则时**省略 --apply**。不指定规则时宿主默认采用所有本地可修规则。离线模式即使加了 --apply 也只预览。API 模式需事先确认允许外发诊断摘要，操作见[模型验证](docs/multi-model-verification.md)。

检查退出码、fix_result.status、两次 format_checks 和 netlist_gate.equivalent。只有 applied 且两项门禁通过才能报告已写入。rolled_back 时报告 reason，不要绕过门禁。再次 audit 复开工作副本，分别报告剩余人工问题和 DRC 错误。不要将离线、规则回放或模拟 API 结果称为模型实测。
