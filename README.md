# easyeda-sch-doctor — 嘉立创 EDA 原理图规范体检与安全自愈 Agent Skill

#嘉立创EDA AI生态热身赛

面向 **嘉立创 EDA 专业版（`.eprj3` / `.esch2`）** 的开源 AI Agent Skill 与确定性原理图体检修复工具链。专门解决 AI 编程助手或脚本批量生成原理图后常见的**“电气勉强连通，但规范告警满屏、文字叠压、符号倒置、属性意外丢失”**问题，并通过**修复前后 `Protel2` 网表等价门禁 + 自动备份回滚**确保绝不改坏原电路。

---

## 核心特性与设计亮点

1. **双层协同架构（大模型决策 + 确定性安全门禁）**
   - AI Agent 负责理解体检报告、区分可安全自动修复项与必须人工核查的故障项；
   - 底层确定性工具链仅用 **Python 3 标准库（零第三方依赖）** 实现，避免大模型直接操作源码改错坐标或误删连线。
2. **无损 `.esch2` 源码解析与改写**
   - 直接解析 V3 文件夹工程 `.esch2`（`<meta>||<payload>|` 多文档流），精确识别内嵌 `SYMBOL`（区分 `docType=18` 网络符号、`2` 普通器件、`20` 图框）与 `DEVICE` 默认封装继承，未修改行原字节写回。
3. **网表等价强制门禁与回滚**
   - 每次自动修复前后均调用本机 `lceda-pro` CLI 导出 `Protel2` 网表与 `format validate`；
   - 对比命名网络及（编号无关的）匿名 `$` 网络引脚集合，一旦发生任何电气差异或格式错误，**立即从内存备份回滚原文件**。
4. **内置 `APP_PROJECT_DIR` 自动暂存兼容**
   - 实测发现 `lceda-pro open --path` 打开非 `APP_PROJECT_DIR` 目录下的 `.eprj3` 工程时会停留在 `notLoaded`；工具内置透明暂存上下文（`staged_project_context`），使任意 GitHub 克隆路径下的测试案例都能一键跑通完整 CLI 检查。
5. **规避客户端已知 API 坑点**
   - 实测 `4.1.128` 中 `SCH_SourcePrimitiveComponent.update` 会清空已有器件的 `Device`/`Footprint` 属性，本项目绝不通过该接口移动/修改器件。

---

## 环境要求与安装

### 1. 前置环境
- **Python 3.10+**（实测环境：Python `3.12.10`，零第三方包依赖，无需 `pip install`）
- **嘉立创 EDA 专业版桌面客户端 v4.1.70+**（实测版本：`4.1.128.eafc08c8`）
  - 启动并登录客户端（CLI 需要与运行中的编辑器本地桥接通信）。
  - 若 `lceda-pro` 未加入系统 `PATH`，可设置环境变量 `EASYEDA_CLI=D:/lceda-pro/lceda-pro.exe`（Windows 下工具也会自动通过注册表与常见目录查找）。

### 2. 获取仓库与挂载为 Agent Skill
```bash
git clone https://github.com/weijia6767-lang/easyeda-sch-doctor.git easyeda-sch-doctor
cd easyeda-sch-doctor
```
- **挂载到 Google Antigravity / Claude Code**：将根目录 `SKILL.md`（或整个仓库文件夹）复制到全局 Skills 目录（例如 `~/.gemini/config/skills/easyeda-sch-doctor/SKILL.md` 或 `~/.claude/skills/easyeda-sch-doctor/SKILL.md`），即可在对话中直接唤起 `easyeda-sch-doctor` Skill。

---

## 快速开始（命令行与一键验收）

### 1. 仅对单个工程体检（不改文件）
```bash
python cli.py audit examples/case1_555_breathing_led --out-json work/audit.json --out-md work/audit.md
```
> 若当前未启动嘉立创 EDA 客户端，可追加 `--static-only` 仅执行静态 `.esch2` 规则体检。

### 2. 运行 Agent 安全自愈工作流
- **宿主 Agent 模式**（配合 Google Antigravity 等宿主执行）：
  ```bash
  python cli.py agent work/my_board --mode host --apply --out-json work/agent_res.json
  ```
- **OpenAI 兼容 API 模式**（可切换 DeepSeek / Qwen / MiniMax 等模型）：
  ```bash
  python cli.py agent work/my_board --mode api --provider-name deepseek --base-url https://api.deepseek.com/v1 --model deepseek-chat --api-key-env DEEPSEEK_API_KEY --apply
  ```

### 3. 一键复现全部 3 个官方测试案例（推荐评委运行）
该命令会自动将 `examples/` 下的 3 个案例拷贝至临时目录 `work/verify/`（不污染原始测试输入），依次完成全链路实机验证并打印 JSON 验收汇总：
```bash
python cli.py verify-cases --cases-dir examples --work-dir work/verify --out-json work/verify_report.json
```

### 4. 运行单元测试与离线回归测试
```bash
python -m unittest discover -s tests -v
```

---

## 3 个内置测试案例与实测预期结果

| 案例目录 | 场景说明 | 修复前状态 | 预期及实测结果（`lceda-pro 4.1.128`） |
| :--- | :--- | :--- | :--- |
| [case1_555_breathing_led](examples/case1_555_breathing_led/README.md) | 真实 AI 生成的 Type-C 锂电 555 呼吸灯板 | 50 项可修规范问题（含冗余 `NET` 叠字、倒置 `GND`），`SCH_Drc` 共 4 条 | 可自动修归 **0**，`SCH_Drc` Error **0**，19 个网络 100% 等价，`format validate` 通过 |
| [case2_lint_defects_board](examples/case2_lint_defects_board/README.md) | 集中埋入 4 类规范缺陷的测试工程 | 55 项可修问题（含离网坐标 `532.5`、紧贴引脚标签、冗余标签、倒置 `GND`） | 可自动修归 **0**，`SCH_Drc` Error **0**，网表 100% 等价，`format validate` 通过 |
| [case3_boundary_fault_board](examples/case3_boundary_fault_board/README.md) | 含缺封装与真断线的异常边界工程 | 50 项可修 + **2 项不可盲修故障**（`C1` 缺封装 + `R7→Q1` 真断线），`SCH_Drc` 共 7 条 | 仅清理安全冗余项，**拒绝盲修 2 项人工故障**（`after_manual: 2`, `after_drc_errors: 2`），不破坏原电路 |

---

## 目标验收表（已完成项）

| 验收维度 | 目标要求 | 实测状态 | 详细数据 |
| :--- | :--- | :---: | :--- |
| 自动体检覆盖率 | 检出 6 类原理图规范/DRC 缺陷并区分人工项 | 已达成 | 见 [docs/acceptance-checklist.md](docs/acceptance-checklist.md) |
| 可修规范告警清零 | Case 1 与 Case 2 `after_auto == 0` | 已达成 | Case 1: `50→0`，Case 2: `55→0` |
| 电气网表安全门禁 | 修复前后 `Protel2` 网表 100% 等价，不一致则回滚 | 已达成 | 3 个案例全通过 + 回滚单测通过 |
| 源码格式校验 | `lceda-pro format validate` `error == 0` | 已达成 | 3 个案例 `format_ok == true` |
| 异常边界安全降级 | Case 3 拒绝盲修并给出人工修复建议 | 已达成 | 保留 `MISSING_FOOTPRINT_OR_DEVICE` 与 `DRC_CHECKFLOATPIN` |
| 模型验证与复现 | 至少 1 家模型实测通过且命令一键可复现 | 已达成 | 见 [docs/multi-model-verification.md](docs/multi-model-verification.md) |

---

## 仓库目录结构

```text
easyeda-sch-doctor/
├── SKILL.md                          # 标准 Agent Skill 描述文件
├── cli.py                            # 根目录快捷 CLI 启动脚本
├── README.md                         # 项目说明与参赛复现指南
├── docs/
│   ├── design.md                     # 架构设计与 .esch2 规范说明
│   ├── implementation-plan.md        # 分阶段开发计划
│   ├── acceptance-checklist.md       # 目标验收表与实机对比数据
│   └── multi-model-verification.md   # 多模型实测与复测指南
├── src/sch_doctor/
│   ├── esch2_parser.py               # 无损 .esch2 解析与 DEVICE/SYMBOL 索引
│   ├── cli_bridge.py                 # 嘉立创 EDA CLI 桥接与暂存上下文
│   ├── netlist_gate.py               # Protel2 网表等价门禁
│   ├── sch_auditor.py                # 静态+动态融合体检器
│   ├── sch_fixer.py                  # 安全修复引擎与备份回滚
│   ├── run_agent.py                  # 宿主/OpenAI兼容多模型 Agent 运行器
│   └── __main__.py                   # CLI 子命令实现
├── examples/                         # 3 个可运行 .eprj3 测试案例
└── tests/                            # 14 项单元测试与离线端到端测试
```

---

## 已知限制与后续演进
1. **画布内联 `NETLABEL` 去重**：当前静态修复聚焦导线组上的 `ATTR(key="NET")` 冗余属性；对于个别通过画布 `NETLABEL` 图元产生的同名提示，后续可扩展同步清理。
2. **多模型扩展验证**：目前已完成 Google Antigravity 宿主全量实机验证，后续可按 [multi-model-verification.md](docs/multi-model-verification.md) 补充更多国内/海外 API 模型实测记录以获取兼容性加分。

---

**参赛话题**：`#嘉立创EDA AI生态热身赛`
