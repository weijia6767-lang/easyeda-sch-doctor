# Case 1：真实 AI 生成的 555 呼吸灯工程 (`555_Breathing_LED_TypeC`)

## 案例来源与问题
该工程为使用嘉立创 EDA CLI 自动生成的锂电池供电 Type-C 充电 555 呼吸灯板原始输出，包含 AI 画图常见的规范缺陷：
- 导线已接 `GND`/`VBUS`/`VBAT`/`VBAT_SW` 网络符号却重复挂载同名 `NET` 标签（触发 `ONENETNAME` 告警与蓝字叠压引脚）；
- 同连通分量导线重复挂了两个 `TRI_WAVE` 标签；
- 部分 `GND` 符号 `rotation=180` 朝上倒置。

## 预期验收结果

实机可修项 50 → 0，DRC 4 → 1，余 ATTRMATCHCODE。保留 13 项人工复核。19 个网络的连接等价。见[完整验收表](../../docs/acceptance-checklist.md)。
