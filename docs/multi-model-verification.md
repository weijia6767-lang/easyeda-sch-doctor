# 模型与宿主验证记录

## 本版宿主工作流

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

- 当前自动测试用模拟 HTTP 响应验证协议、非法规则过滤和人工清单保护。没有向第三方 API 发送工程，未计作真实 API 厂商通过。
- 仓库早期文档曾记录 Google Antigravity / Gemini 4 Neon (High) 宿主测试。该记录对应旧规则，未用当前版本重新验证，不与本次宿主记录合并计数。
- [赛事要求](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)要求至少一家模型厂商的可复现运行记录。比较其他厂商时使用相同提交和相同测试组，每家只计一次。
