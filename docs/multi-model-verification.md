# 模型与宿主验证记录

## 2027-01-01 · 独立 OpenAI 兼容 HTTP 服务

已使用 llama.cpp b13869 加载 Qwen2.5-1.5B-Instruct Q4_K_M，在回环地址启动独立推理进程。通过原生 `--mode api` 执行双页只读决策及单页修复。[复现与证据](multipage-api.md)包含实际模型返回、用量、程序过滤和复验结果。该测试不计作云端模型服务商认证。

## 2027-01-01 · 公开 I²C 集线板，Codex CLI 实际推理

Windows，Python 3.12.14，嘉立创 EDA 专业版 4.1.128。OpenAI Codex v0.180.0-alpha.5.1 报告提供商 `openai`、模型标识 `gpt-6.3-astra`，进程耗时 10.42 秒，退出码 0。调用方式为宿主 CLI，未使用下文的兼容 API 路径。仅此处的 I²C 原图重新调用模型。其余[五例汇总](public-circuits.md)使用本地规则。

复现时将[指定提交的 I²C 工程](public-circuits.md)完整放入 `work/openboards/i2c/`。先启动客户端，确保本机 Codex CLI 已登录，再在仓库根目录运行以下命令。请求会使用当前账户的模型额度。该演示脚本仅用于此公开样本。

```powershell
python -B -S -X utf8 docs/reproduction/codex_i2c.py work/openboards/i2c work/i2c-fresh
```

请指定尚不存在的输出目录。脚本在空临时目录启动只读的 `codex exec`，通过标准输入传入规则统计、随机编号和中文指令。模型可全选、部分选择或拒绝。请求中不含图纸、坐标和网表。收到新生成的 decision.json 后，先验证编号和规则范围，再用 `run_agent_workflow` 执行批准列表。没有批准规则时不修改副本。期望每次接受的操作都是本地可修项，格式无错误，不引入 DRC 错误，复开后网表等价。默认模型和回复可能随环境变化。

本次编号 `aca419acd1`，批准清理冗余属性 18 项、移动网络标签 6 项、移动器件位号 1 项。复开后 5 网、28 个引脚保持一致，6 处符号压线和 4 处标签遮挡保留人工确认，DRC 仍有 1 条 ATTRMATCHCODE 警告。可直接核对[请求、回复和复验摘要](reproduction/i2c-evidence.json)。该编号由脚本生成，用于关联记录。

## 2026-12-22 · 对话宿主工作流

2026-12-22，OpenAI Codex 宿主，GPT-6。这里记录由对话宿主读取诊断、选定规则并运行 CLI 的过程。CLI 不获取宿主的模型版本或私有对话，JSON 只能证明规则输入、实际执行和客户端结果。公开提交时建议附上可见的宿主操作录屏，供评委复核。未实测一键安装或自动发现 Skill。

**复测提示词**

> 请按本仓库 SKILL.md 体检三个 examples 工程。先列出可自动处理和需要人工复核的对象，再给出允许的规则。只在验收副本上运行，禁止补线或 NC。报告网表、格式、DRC 以及第三例仍保留的故障。

**本次判断**。三例均存在冗余标签、离网或端点遮挡，以及可重新定位的器件文字。允许下列四类规则。受阻电源符号、无安全位置的文字、第三例 C1 和断线保留人工处理。先查看离线体检，再在已连接的客户端中重放本次选择。

```bash
python -B -S -X utf8 cli.py verify-cases --static-only --out-json work/preview.json
python -B -S -X utf8 cli.py verify-cases --approve-rule REDUNDANT_WIRE_NET --approve-rule NET_LABEL_OFF_GRID --approve-rule LABEL_PIN_OVERLAP --approve-rule COMPONENT_TEXT_OVERLAP --out-json work/host.json
```

对照[实机 JSON](host-verification.json)中的 requested_rules、各例 approved_rules、actions、review 和[前后指标](acceptance-checklist.md)。重放命令不调用模型，不单独统计为新厂商。JSON 已去掉本机工作路径。

## OpenAI 兼容 API 的复测方法

用环境变量传入服务商密钥。仅在允许外发诊断摘要时启用。请求含工程文件名、统计、问题描述、位号及网络名称。请勿将私有工程日志、密钥或模型原始响应直接提交到仓库。下例在 PowerShell 中使用已配置的环境变量，先做决策测试。

```powershell
python -X utf8 cli.py agent examples/case3_boundary_fault_board --mode api --provider-name $env:MODEL_PROVIDER --base-url $env:MODEL_BASE_URL --model $env:MODEL_ID --api-key-env MODEL_API_KEY --static-only --out-json work/api-plan.json
```

MODEL_BASE_URL 应指向兼容服务的基础地址，客户端追加 `/chat/completions`。正式测试时为三例分别建立新副本，把路径换成副本，去掉 `--static-only` 并加 `--apply`。记录实际服务商、模型版本、提交号、输入、执行命令、三例决策差异和复验结果。模型返回的 manual 建议单独保存，不能覆盖本地人工清单。

## 证据边界

- 自动测试使用模拟 HTTP 响应验证协议、非法规则过滤和人工清单保护。独立本机 API 已另行实测，未向第三方云端兼容 API 发送工程。
- 仓库早期文档曾记录 Google Antigravity / Gemini 4 Neon (High) 宿主测试。该记录对应旧规则，未用当前版本重新验证，不与本次宿主记录合并计数。
- [赛事要求](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)要求至少一家模型厂商的可复现运行记录。比较其他厂商时使用相同提交和相同测试组，每家只计一次。
