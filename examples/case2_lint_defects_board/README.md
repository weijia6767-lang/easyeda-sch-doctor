# Case 2：典型规范缺陷合集板 (`case2_lint_defects_board`)

## 埋入缺陷
在有效 `.eprj3` 工程基础上集中注入 4 类可安全自动修复的规范问题：
1. `REDUNDANT_WIRE_NET`：电源/地导线冗余同名网络标签 + 同连通分量重复信号标签；
2. `INVERTED_NET_FLAG`：倒置向上的 `GND` 符号；
3. `NET_LABEL_OFF_GRID`：`CHRG`/`STDBY` 网络标签坐标偏移至非 5mil 网格点 (`532.5`)；
4. `LABEL_PIN_OVERLAP`：`CC1` 标签紧贴引脚端 (`x=120`) 遮挡引脚编号。

## 预期验收结果
- 一键检出全部 4 类缺陷；
- 修复后 4 类可自动修缺陷全部清零（`after_auto == 0`、`after_manual == 0`）；
- 网表 100% 等价，`format validate` `error == 0`。
