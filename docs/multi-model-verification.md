# 模型接入与多模型验证记录

本项目支持以两种方式接入大模型（满足赛事“AI Agent 赛道”模型接入与可复现验证要求）：
1. **宿主 Agent Skill 模式（`--mode host`）**：通过根目录 [SKILL.md](../SKILL.md) 直接挂载到 Google Antigravity、Claude Code 等支持 Agent Skills 的宿主平台运行。
2. **OpenAI 兼容 API 模式（`--mode api`）**：内置零依赖 `urllib.request` 客户端（`src/sch_doctor/run_agent.py`），可对接任意提供 `/v1/chat/completions` 接口的大模型厂商。

---

## 一、已实测通过记录

| 序号 | 宿主 / 模型厂商 | 模型名称及版本 | 接入方式 | 测试样例 | 实测结果 |
| :---: | :--- | :--- | :--- | :--- | :--- |
| 1 | Google Antigravity | Gemini 4 Neon (High) | 宿主 Agent (`SKILL.md` + `mode=host`) | `case1`、`case2`、`case3` | **全部通过**：3 个案例完整完成 `audit → fix → 网表门禁 → format validate` 闭环，详见 [acceptance-checklist.md](./acceptance-checklist.md) |

### 复现命令（Google Antigravity 宿主实测）
```bash
python cli.py verify-cases --cases-dir examples --work-dir work/verify --out-json work/verify_report.json
```

---

## 二、其他主流模型厂商一键验证命令模板

使用同一项目版本与同一组测试样例（建议先复制案例到临时目录 `work/` 再测试），配置对应厂商 API Key 环境变量即可验证：

### 1. DeepSeek
```bash
set DEEPSEEK_API_KEY=你的密钥
python cli.py agent work/verify_ds/case1 --mode api --provider-name deepseek --base-url https://api.deepseek.com/v1 --model deepseek-chat --api-key-env DEEPSEEK_API_KEY --apply --out-json work/ds_case1.json
```

### 2. 通义千问 (Qwen / DashScope OpenAI 兼容模式)
```bash
set DASHSCOPE_API_KEY=你的密钥
python cli.py agent work/verify_qwen/case1 --mode api --provider-name aliyun-bailian --base-url https://dashscope.aliyuncs.com/compatible-mode/v1 --model qwen-plus --api-key-env DASHSCOPE_API_KEY --apply --out-json work/qwen_case1.json
```

### 3. MiniMax / Kimi / GLM / 本地 Ollama
只需替换 `--provider-name`、`--base-url`、`--model` 与 `--api-key-env` 参数，使用相同 `case1`–`case3` 样例即可输出标准化对比报告，且所有模型的决策仍严格受本地白名单与网表等价门禁约束。
