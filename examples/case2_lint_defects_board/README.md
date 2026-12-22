# Case 2：典型规范缺陷合集板 (`case2_lint_defects_board`)

## 埋入缺陷
在有效 `.eprj3` 工程基础上集中注入 4 类待分级处理的规范问题：
1. `REDUNDANT_WIRE_NET`：电源/地导线冗余同名网络标签 + 同连通分量重复信号标签；
2. `INVERTED_NET_FLAG`：倒置向上的 `GND` 符号；
3. `NET_LABEL_OFF_GRID`：`CHRG`/`STDBY` 网络标签坐标偏移至非 5mil 网格点 (`532.5`)；
4. `LABEL_PIN_OVERLAP`：`CC1` 标签紧贴引脚端 (`x=120`) 遮挡引脚编号。

## 预期验收结果

实机可修项 52 → 0，DRC 4 → 1。受阻的 8 个倒置符号及 5 处文字或标签转人工。CHRG 和 STDBY 各有一处离网位置仍需复核。见[完整验收表](../../docs/acceptance-checklist.md)。
