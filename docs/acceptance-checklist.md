# 目标验收表（实机实测记录）

- **测试时间**：2026-12-14
- **客户端环境**：嘉立创 EDA 专业版 `4.1.128.eafc08c8`（Windows 11 x64，`D:/lceda-pro/lceda-pro.exe`）
- **复现命令**：
  ```bash
  python cli.py verify-cases --cases-dir examples --work-dir work/verify --out-json work/verify_report.json
  ```

## 一、目标验收指标对照

| 验收项 | 立项承诺指标 | 实测结果 | 结论 |
| :--- | :--- | :--- | :--- |
| 规范缺陷检出能力 | 覆盖冗余网络名、符号倒置、标签离网、标签遮挡、缺封装/器件、断线悬空脚 | 全部 6 类规则均有单测与实机案例覆盖 | 通过 |
| 可自动修规范清零 | Case 1 与 Case 2 可自动修告警清零，无误报正常器件 | Case 1 `50 → 0`；Case 2 `55 → 0`；`manual_only: 0` | 通过 |
| 电气网表安全门禁 | 自动修复前后 `Protel2` 网表 100% 等价，不一致时自动回滚 | Case 1–3 `netlist_equivalent == true`；回滚单测通过 | 通过 |
| `.esch2` 源码校验 | 修复后通过 `lceda-pro format validate`（`error == 0`） | Case 1–3 `format_ok == true` | 通过 |
| 异常与安全边界 | Case 3 拒绝盲修缺封装与真断线，保留完整人工建议 | Case 3 保留 `after_manual: 2`、`after_drc_errors: 2`，未破坏工程 | 通过 |
| 零第三方依赖 | 仅用 Python 3 标准库 + 本机嘉立创 EDA CLI | 已在 Python 3.12.10 验证，无需 `pip install` | 通过 |

## 二、3 个内置案例修复前后实测数据

| 测试案例 | 修复前静态可修项 | 修复前人工项 | 修复前 `SCH_Drc` 总数 | 修复后静态可修项 | 修复后人工项 | 修复后 `SCH_Drc` 总数（其中 Error） | 网表等价门禁 | 源码格式校验 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `case1_555_breathing_led` | 50 | 0 | 4 | **0** | 0 | 2（**0**） | 通过 (`true`) | 通过 (`true`) |
| `case2_lint_defects_board` | 55 | 0 | 4 | **0** | 0 | 2（**0**） | 通过 (`true`) | 通过 (`true`) |
| `case3_boundary_fault_board` | 50 | 2 | 7 | **0** | **2**（拒绝盲修） | 5（**2**） | 通过 (`true`) | 通过 (`true`) |

> 注：Case 1 与 Case 2 修复后残留的 2 条 `SCH_Drc` 均属于非阻断警告（器件 `Q1` 系统库属性提示 `ATTRMATCHCODE`，以及画布内联 `NETLABEL` 引起的 `ONENETNAME` 警告），Error 与 FatalError 均为 **0**。
