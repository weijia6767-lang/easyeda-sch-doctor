# `easyeda-sch-doctor` 设计方案

## 1. 背景与痛点
随着 AI 编程助手（Google Antigravity、Claude Code 等）结合嘉立创 EDA 专业版 CLI（`lceda-pro` / `easyeda-pro` v4.1.70+）实现原理图自动化绘制，AI 生成的原理图往往存在“电气连通，但规范和可读性存在缺陷”的共性问题：
1. **重复网络名（`ONENETNAME`）与叠字**：导线已连接电源/地符号，却又附带同名 `NET` 标签，引发 DRC 警告并造成蓝字叠压引脚。
2. **电源/地符号倒置**：部分 `GND` 符号被旋转为 `180°` 朝上或 `Power` 符号朝下，不符合原理图绘制规范。
3. **标签偏离网格（`NETOBJECTONGRID`）与遮挡引脚**：自动生成的 `NET` 标签取首段中点，奇数长度线段会产生 `.5` 坐标或紧贴引脚编号。
4. **未标记 No-Connect 的悬空引脚（`CHECKFLOATPIN`）**：未连接数据引脚/安装脚未显式标记 NC。
5. **CLI 增量操作踩坑导致器件属性丢失（`MISSDEVICE` / `MISSFOOTPRINT`）**：例如 `4.1.128` 中调用 `SCH_SourcePrimitiveComponent.update` 会清空器件封装与器件关联。
6. **真断线与缺封装等不可盲修错误**：需要清晰拦截并提示人工介入，防止 AI 强行“篡改”电路。

## 2. 系统架构
采用 **“确定性解析与安全门禁 + AI Agent 决策编排”** 双层架构，纯 Python 3.12 标准库实现，零第三方依赖：

1. **`.esch2` 无损解析器 (`src/sch_doctor/esch2_parser.py`)**
   - 原生支持嘉立创 EDA V3 文件夹化工程 `.eprj3` 下的 `.esch2` 多文档流格式（`<meta_json>||<payload_json>|`）。
   - 解析内嵌 `SYMBOL`（区分 `docType=2` 普通器件、`18` 网络符号、`20` 图框）、`SCH_PAGE` 中的 `COMPONENT`、`ATTR`、`WIRE`、`LINE`、`PIN`。
   - 未修改行保持原字节写回，已修改行保持规范格式与 UTF-8 无 BOM 编码。
2. **CLI 桥接层 (`src/sch_doctor/cli_bridge.py`)**
   - 自动发现本机 `lceda-pro` / `easyeda-pro` 可执行文件（`EASYEDA_CLI` 环境变量 → `PATH` → 注册表 → 常见安装目录）。
   - 封装 `doctor`、`open`、`invoke --code-file`、`format validate`、`session close`，绕开 Windows PowerShell 直接捕获 stdout 为空的陷阱。
3. **网表等价门禁 (`src/sch_doctor/netlist_gate.py`)**
   - 解析 `Protel2` 网表，精准比对命名网络的引脚集合，并对匿名网络（`$xxx`）按引脚集合进行编号无关比对。
   - **安全红线**：任何自动修复前后若出现网表不等价，或 `format validate` 出现 `error`，立即从备份自动回滚 `.esch2` 文件。
4. **规范体检器 (`src/sch_doctor/sch_auditor.py`)**
   - 融合 `.esch2` 静态分析与嘉立创 EDA CLI 动态检查（`SCH_Drc`、`SCH_Netlist`、`checkComponentOverlaps`、`format validate`），将问题清晰划分为 `auto_fixable=True`（可自动安全修复）与 `manual_only`（需人工确认/处理）。
5. **安全修复引擎 (`src/sch_doctor/sch_fixer.py`)**
   - 仅执行可保证电气等价的安全动作（清理冗余导线 `NET` 标签、网格对齐与防遮挡偏移、扶正倒置 `GND` 并调整引线、可选白名单 `setNoConnect`），并全流程受网表门禁与备份回滚保护。
6. **Agent Skill 与多模型运行器 (`SKILL.md`, `src/sch_doctor/run_agent.py`)**
   - 提供标准 `SKILL.md` 供 Google Antigravity / Claude Code 等宿主直接挂载。
   - 提供零依赖 OpenAI Chat Completions 兼容接口运行器，支持对接多家大模型厂商进行决策与多模型兼容性验证。

## 3. 已确认的 `.esch2` 真实格式规范（基于 JLCEDA Pro `4.1.128` 实测）
- 每行记录格式：`<meta_json>||<payload_json>|`（支持空 payload `<meta_json>|||`）。
- 嵌入符号定义以 `DOCHEAD`（`docType: "SYMBOL"`, `uuid`）开头，紧随 `META`（`docType: 18` 为网络符号，`2` 为普通器件，`20` 为图框；`title` 区分 `Power-...` 与 `Ground-...`）。
- 图页内网络符号是 `COMPONENT` 记录，子 `ATTR` 包含 `key: "Global Net Name"` 与 `key: "Symbol"`；`rotation=0` 时 `Ground` 朝下、`Power` 朝上，`rotation=180` 时倒置。
- 导线以 `WIRE`（组 ID）+ `LINE`（`lineGroup` 指向组 ID）+ `ATTR`（`parentId` 指向组 ID，`key: "NET"`, `value: "<网名>"`, `x`, `y`）表示。

## 4. 目标验收表
| 验收维度 | 量化指标 | 验证案例 |
| :--- | :--- | :--- |
| 体检检出能力 | 覆盖 6 类原理图规范/DRC 缺陷并正确区分自动修与人工项 | Case 1, Case 2, Case 3 |
| 规范告警清零 | Case 1 与 Case 2 可自动修规范告警（`ONENETNAME`/倒置/离网）清零 | Case 1, Case 2 |
| 电气网表门禁 | 自动修复前后 `Protel2` 网表 100% 等价，零误连/断连 | Case 1, Case 2 |
| 格式源码校验 | 修复后 `.esch2` 通过 `lceda-pro format validate`（`error == 0`） | Case 1, Case 2 |
| 异常安全边界 | 对 `MISSFOOTPRINT` 与真断线拒绝盲修，保持原工程完整 | Case 3 |
| 多模型与平台兼容 | 支持 Google Antigravity Skill 规范与 OpenAI 兼容多模型接口 | Case 1–3 |
