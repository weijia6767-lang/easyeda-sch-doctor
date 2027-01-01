# 五种公开电路的来源与复核记录

2027 年 1 月 1 日 · EasyEDA SCH Doctor · 嘉立创 EDA 专业版单页原理图

下表的工程链接固定到本次取样的 Git 提交。版本取自每个 `.esch2` 中 `SCH_PAGE` 的 `editVersion` 字段，表示源文件的编辑版本。每个仓库采用 MIT 许可，链接指向相同提交的许可原文。

| 目录 | 原始工程与用途 | 编辑版本 | 原作者及许可 |
|---|---|---|---|
| i2c | [3.3 V I²C 传感器集线板](https://github.com/LeoLin990405/lceda-eda-bench/tree/d7c20ba4da9fa3576fd3394a9894d89a26850e06/fixtures/board-i2c-sensor-bus)，检查多连接器总线上的网络名和标签 | 4.1.128 | © 2026 Leo Lin · [MIT](https://github.com/LeoLin990405/lceda-eda-bench/blob/d7c20ba4da9fa3576fd3394a9894d89a26850e06/LICENSE) |
| tia | [光电跨阻放大器](https://github.com/setsuna2026/OptoLint-CLI/tree/b84829234f7fc7485f7188aab8cb3ec76013e418/samples/real_eprj3/opto_tia_demo)，检查文字排布与悬空提示 | 4.1.148 | © 2026 Miguel · [MIT](https://github.com/setsuna2026/OptoLint-CLI/blob/b84829234f7fc7485f7188aab8cb3ec76013e418/LICENSE) |
| ldo | [AMS1117 线性稳压器](https://github.com/setsuna2026/OptoLint-CLI/tree/b84829234f7fc7485f7188aab8cb3ec76013e418/samples/real_eprj3/normal_ldo_demo)，检查电源网络名与元件文字 | 4.1.148 | © 2026 Miguel · [MIT](https://github.com/setsuna2026/OptoLint-CLI/blob/b84829234f7fc7485f7188aab8cb3ec76013e418/LICENSE) |
| rc | [二级 RC 滤波器](https://github.com/LilMonsterOvO/lceda-spice/tree/293470eedf308e0fa9a950b373c31589b803c405/examples/04_wired_rc_selection_demo)，检查级间标签与单引脚网络 | 4.1.123 | © 2026 Haoran Liu · [MIT](https://github.com/LilMonsterOvO/lceda-spice/blob/293470eedf308e0fa9a950b373c31589b803c405/LICENSE) |
| buck | [12 V 转 5 V Buck 降压器](https://github.com/LilMonsterOvO/lceda-spice/tree/293470eedf308e0fa9a950b373c31589b803c405/examples/05_buck_wired_selection_demo)，检查开关电源原理图的标注和连线提示 | 4.1.123 | © 2026 Haoran Liu · [MIT](https://github.com/LilMonsterOvO/lceda-spice/blob/293470eedf308e0fa9a950b373c31589b803c405/LICENSE) |

每套取样包括工程清单、单页原理图、原理图配置、PCB、拼板及仓库根目录的 `LICENSE`。30 份文件逐一比对 Git blob 标识，均与上游固定提交一致。每套 `project/` 保留原样的 `LICENSE`，再分发工程时须随附版权和许可声明。

## 修复前后

以下为五次独立的规则修复记录。表中“问题”取自审查报告的 `total_issues`。DRC 警告单列，可能与问题记录重合，请勿相加。网络和引脚数取自 Protel2 网表。

| 工程 | 问题（前 → 后） | 执行动作 | DRC 警告（前 → 后） | 网络 / 引脚 | 仍需检查 |
|---|---:|---:|---:|---:|---|
| I²C | 35 → 10 | 25 | 1 → 1 | 5 / 28 | 6 处符号与引线重叠、4 处标签与引脚重叠 |
| 光电跨阻 | 48 → 6 | 42 | 7 → 3 | 9 / 29 | 单引脚网络、悬空引线和引脚、元件文字重叠 |
| LDO | 13 → 0 | 13 | 1 → 0 | 3 / 15 | 本轮检查规则未检出剩余问题 |
| RC | 8 → 2 | 6 | 5 → 2 | 4 / 8 | 单引脚网络和悬空引线 |
| Buck | 12 → 3 | 9 | 5 → 2 | 5 / 13 | 标签与引脚重叠、单引脚网络和悬空引线 |
| **合计** | **116 → 21** | **95** | **19 → 8** | **26 / 93** | **21 项均需人工复核** |

五套工程各自只改动副本中的一份 `.esch2`。逐一比对 `pre.json` 和 `post.json`，每组导出的 Protel2 网表全文一致。五份 `fix.json` 的状态均为 `applied`，网表等价检查均通过。修复前后 DRC 错误均为 0。格式检查共 10 次，每次均为 0 错误、1 条 `COMPANION_MISSING` 警告和 1 条 `REF_UNVERIFIABLE` 信息。I²C、RC 和 Buck 各保留一条 `ATTRMATCHCODE` 警告。

## 复核范围

- 在本地工作目录中，各样本的 `pre.json`、`fix.json`、`post.json` 分别记录初检、修复和复检。`result.json` 中的 `source` 保存输入文件的 SHA-256。核对时确认原始样本哈希与记录一致，修复副本的清单、配置、PCB、拼板及许可文件均与原始样本一致。
- 本组按检测到的可修复规则执行，不能据此认定大模型参与了这五次决策。模型调用须单独核对请求和返回记录。
- 五套均为公开示例。RC 与 Buck 共用一个图页 UUID，测试时分别加载。样本覆盖三种文件编辑版本，只验证本次运行环境中的单页读写，不证明所有客户端版本或多页工程都兼容。
- 网表一致只能说明本次导出的连通信息得到保留。未开展实物通电、波形测量、SPICE 性能仿真或 PCB 功能验证。单引脚网络、悬空和重叠提示需结合设计意图判断。
