# `easyeda-sch-doctor` 实施计划

1. **Task 1**：初始化 Git 仓库、目录骨架与设计文档（已完成真实 `.esch2` 结构采样）。
2. **Task 2**：TDD 实现 `.esch2` 无损解析器 (`esch2_parser.py`) 与嘉立创 EDA CLI 桥接层 (`cli_bridge.py`)。
3. **Task 3**：TDD 实现 `Protel2` 网表等价门禁 (`netlist_gate.py`) 与 6 类原理图规范体检器 (`sch_auditor.py`)。
4. **Task 4**：TDD 实现带网表等价门禁与自动回滚的安全修复引擎 (`sch_fixer.py`)。
5. **Task 5**：实现通用 `SKILL.md`、OpenAI 兼容多模型运行器 (`run_agent.py`) 与统一 CLI 入口 (`__main__.py`)。
6. **Task 6**：构建 3 个内置可运行 `.eprj3` 测试案例（Case 1 真实 555 呼吸灯板、Case 2 多缺陷集成板、Case 3 异常边界板），并在本机 `lceda-pro 4.1.128` 上完成全链路端到端实测验证。
7. **Task 7**：完善参赛级中文 `README.md`（含 `#嘉立创EDA AI生态热身赛`）、验收清单与多模型实测报告，完成全量单元测试与 Git 历史检查。
