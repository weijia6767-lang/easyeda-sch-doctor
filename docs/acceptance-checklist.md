# 目标验收表

2026-12-22 · Windows · Python 3.12.10（-S）· 嘉立创 EDA 专业版 4.1.128。使用仓库三例的独立副本，按[宿主复测命令](multi-model-verification.md)运行。下表来自[本次验收 JSON](host-verification.json)，已移除工作目录。原仓库 12 月 14 日的数据与本版规则不同。

| 案例 | 可自动修复项 | 人工项 | DRC 总数 | 修复后 DRC 错误 | Protel2 网络数 | 网表等价 | 格式错误 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 555 呼吸灯 | 50 → 0 | 13 → 13 | 4 → 1 | 0 | 19 → 19 | 通过 | 0 → 0 |
| 多缺陷板 | 52 → 0 | 13 → 13 | 4 → 1 | 0 | 19 → 19 | 通过 | 0 → 0 |
| 故障边界板 | 50 → 0 | 15 → 15 | 7 → 4 | 2 | 18 → 18 | 通过 | 0 → 0 |

## 如何复查

- 每例删除 41 个重复网络属性，避让 5 个网络标签和 3 个器件文字，另分别调整 1、3、1 个离网位置。修改前后只发现 P1.esch2 内容变化。核对 actions 的图元 ID 和 review 的坐标。比较网络数仅供辅助，门禁实际比较引脚集合与器件记录。
- 每例保留 8 个受阻倒置符号，以及 CHRG、STDBY、U1 位号和两个 LED 名称。后五项没有满足当前约束的落点。第二例中两个 y=540 的标签仍偏离网格。不能把可修项归零解释为整页无重叠或所有符号均已扶正。
- 第三例另保留 C1 器件关联缺失和 CHECKFLOATPIN。复开 DRC 应含 MISSDEVICE、MISSFOOTPRINT、CHECKFLOATPIN 和 ATTRMATCHCODE。前两例仅留 ATTRMATCHCODE。人工清单与 DRC 分别统计，同一故障可出现在两个维度。
- 六次格式检查均为 0 错误、1 警告、2 信息。保留 COMPANION_MISSING、CRLF_DETECTED 和 REF_UNVERIFIABLE。不同换行设置可能改变提示数。
- 不连接客户端时运行 `python -B -S -X utf8 cli.py verify-cases --static-only`。预期三例可修项分别为 50、52、50，候选均降到 0，人工项分别为 13、13、14。第三例缺少官方动态悬空脚诊断，离线不能证明等价。

## 通过标准与失败路径

`verify-cases` 的退出码为 0 且顶层 passed 为 true 表示当前模式通过。动态验收须看到三例 applied、format_ok 与 netlist_equivalent 均为 true、复开可修项为零，并保留边界故障。各行实际数字在上表，命令按行为条件判定，未将所有数量固定为常量。

`python -B -S -X utf8 -m unittest discover -s tests -v` 覆盖异常与负例。包括损坏或空网表、器件属性变化、格式结果缺失、超时、新增 DRC 错误、重复 ID、离线不写入、模型越权、部分样例缺失及重复使用工作目录。故障注入测试与真实客户端结果分开统计。

## 可视化报告复验

2026-12-22 在 4.1.128 客户端用同一组四类规则运行，三例均通过。命令在仓库根目录执行。

```bash
python -B -S -X utf8 cli.py verify-cases --html --work-dir work/visual --approve-rule REDUNDANT_WIRE_NET --approve-rule NET_LABEL_OFF_GRID --approve-rule LABEL_PIN_OVERLAP --approve-rule COMPONENT_TEXT_OVERLAP --out-json work/visual-final.json
```

| 副本 | 复核入口 | 可逐项定位的修改 | 人工复核 | 客户端 DRC | 逐网对比 |
|---|---|---:|---:|---|---|
| 呼吸灯 | [GND 和 U2.Name](reports/555.html) | 50 | 13 | 4 → 1 | 19 网等价 |
| 多缺陷板 | [CHRG 和 STDBY](reports/labels.html) | 52 | 13 | 4 → 1 | 19 网等价 |
| 故障边界板 | [C1 与悬空引脚](reports/boundary.html) | 50 | 15 | 7 → 4 | 18 网等价 |

三个工程的 152 次操作均可在原始 SVG 查到目标 ID。每例 41 个被删除的文字 ID 在结果 SVG 中消失，其余移动或旋转文字保留 ID。第 3 例 CHECKFLOATPIN 对应 R7.2 与 Q1.1，定位取自客户端 DRC 的图元 ID 和图纸中的引脚路径起点。器件及电源符号采用工程坐标。电气复验页可展开逐网引脚、格式警告、执行规则和 DRC 原始规则名。三例均保留了人工项。报告仅核验本轮修改的电气等价性。

打开方式为下载 HTML 后使用浏览器离线打开。可在“电气复验”底部导出两份 SVG 和 JSON。报告中 `old` 和 `new` 使用 SVG 视口坐标，界面将 Y 轴反转回原理图数值。悬空脚的 `ends` 保存各个端点，列表定位取中心。对没有坐标的诊断只展示诊断信息。
