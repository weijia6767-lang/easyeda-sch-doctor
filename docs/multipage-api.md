# 双页工程与独立兼容 API 验收

2027-01-01，Windows、Python 3.12.14 标准库、嘉立创 EDA 专业版 4.1.128。在 `bcc120d` 的工作区快照上测试。以下命令均从仓库根目录运行。样本和许可随本次验收包提供。

## 同一原理图内的多页只读体检

| 输入 | 图页及器件 | 网数 / 引脚 | 跨页网与 P1 + P2 引脚 | 逐页观察 → 合并 DRC |
|---|---|---|---|---|
| [公开传感器节点](https://github.com/LeoLin990405/lceda-eda-bench/tree/d7c20ba4da9fa3576fd3394a9894d89a26850e06/fixtures/board-multisheet-sensor-node) | USB-C 供电 11、I²C 总线 9 | 10 / 62 | GND 15 + 10，VDD_3V3 6 + 8 | 1 + 1 → 1 |
| 自建共地对照 | I²C 9、LDO 6 | 7 / 43 | GND 10 + 6 | 2 + 2 → 2 |

对照样本取自[公开单页样本](public-circuits.md)的 I²C 和线性稳压工程，第二页位号和 Unique ID 数字加 100，保持两路 3.3 V 网名独立。它仅用于测试。两工程均在同一原理图下含两页。每次激活不同图页，客户端都返回整张原理图的相同 Protel2 网表和 DRC，而器件重叠检查只覆盖当前页。按图页 UUID 与磁盘清单核对，按完整 DRC 记录合并，保留任一页内该条目的最大出现次数。若不同页返回不同内容，保留差异。跨页警告列出涉及的图页，无法确定来源的单脚网保留在工程级。

原始传感器节点有 1 条跨页 ATTRMATCHCODE。对照工程有 P1 的 ATTRMATCHCODE 和 P2 的 ONENETNAME。两工程各页格式检查均无错误，仍各有 1 条 COMPANION_MISSING 警告及 1 条 REF_UNVERIFIABLE 信息。客户端未报器件重叠。静态候选分别 60、38 项，人工复核 11、10 项。候选数量不代表可对多页执行修改。

```powershell
python -B -S -X utf8 cli.py audit work/multipublic/board-multisheet-sensor-node --out-json work/sensor.json --out-md work/sensor.md
python -B -S -X utf8 cli.py audit work/multibuild/fixture --out-json work/pair.json --out-md work/pair.md
```

在两份隔离副本上，`fix`、`repair`、`agent --mode api --apply` 共六次拒绝均退出 2，未产生修复目录。源文件和副本前后 SHA-256 一致。未验证多页自动修复或多个原理图之间的合并网表。遇到跨原理图工程仅做静态检查。

## 独立本机 API

使用[官方 llama.cpp b13869](https://github.com/ggml-org/llama.cpp/releases/tag/b13869) Windows CPU 版运行 [Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/main) 的 Q4_K_M 权重。文件 SHA-256 分别为 `6521524fa90c5dc8f7f0f1b03796c944868c9a2064c66a921b48e58be30ad2fa` 和 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`。服务单独启动，绑定 127.0.0.1，使用随机临时凭据。未经认证的模型列表查询返回 401。CLI 使用标准库向 `/v1/chat/completions` 发送诊断摘要。服务端 JSON Schema 只约束输出结构，不预先给定批准列表。未调用 Codex 宿主或第三方云端兼容服务。

| 首次请求 | 模式 | 模型用量 | 实际执行 |
|---|---|---:|---|
| 公开传感器节点 | 双页静态诊断后调用 API | 6,879 tokens | 只读，保留 11 项人工复核 |
| 自建共地对照 | 双页静态诊断后调用 API | 4,822 tokens | 只读，保留 10 项人工复核 |
| 线性稳压 | 单页副本，动态体检并执行 | 1,592 tokens | 4 处器件文字、2 处网络标签，13 → 7 项，DRC 1 → 1 |
| 二级 RC | 单页副本，动态体检并执行 | 1,235 tokens | 4 处冗余属性、2 处网络标签，8 → 2 项，DRC 5 → 2 |

两份单页副本复开后分别有 3、4 个网络，Protel2 等价。LDO 剩余 7 项冗余属性未获批准，RC 仍有单引脚网和悬空警告。双页只读调用中，模型曾错误地说已经完成修复。现在 `decision.summary` 由程序按执行结果生成，模型原话保留在 `decision.model_summary` 和 `llm_meta.raw_response`，不能作为写入证明。核对批准列表、本地人工清单、实际动作和复开结果。首次 LDO 在新增 HTTP 元数据前运行，仅有原始返回和用量，未补造响应 ID。

### 最终复测

增加返回状态和模型原话分栏后，双页共地对照重新执行了动态只读体检与真实推理。模型仍声称完成了修改，程序记录“只读，未写入”，文件哈希一致。LDO 使用另一份全新副本复测，仍只执行 6 项。两次均返回 HTTP 200 和 stop，分别使用 4,823 和 1,594 tokens。详见[六次请求及客户端验收数据](reproduction/multipage-api.json)。本轮 6 次真实推理中，5 次保留了 HTTP 状态和响应 ID。服务在验收后关闭。

### 如何复现

对已启动的本机服务，以下 PowerShell 命令假定已将临时密钥提供给 `SCH_LOCAL_BEARER`，并完成客户端登录。使用新副本。不要把密钥写入文档。双页请求去掉 `--static-only` 可使用客户端动态体检，仍不得添加 `--apply`。

```powershell
$model = 'Qwen2.5-1.5B-Instruct-Q4_K_M'
$base = 'http://127.0.0.1:18263/v1'
python -B -S -X utf8 cli.py agent work/multibuild/fixture --mode api --base-url $base --model $model --provider-name llama.cpp --api-key-env SCH_LOCAL_BEARER --static-only --out-json work/plan.json
python -B -S -X utf8 -c "import shutil; shutil.copytree('work/openboards/rc','work/fresh-rc')"
python -B -S -X utf8 cli.py agent work/fresh-rc --mode api --base-url $base --model $model --provider-name llama.cpp --api-key-env SCH_LOCAL_BEARER --apply --out-json work/rc-run.json
python -B -S -X utf8 cli.py audit work/fresh-rc --out-json work/reopened.json
```

验收包另附 `work/validation/recheck.py`。本机复测时将已校验的服务器解压至 `work/inference/bin/`，模型保存为 `work/inference/qwen.gguf`。运行 `python -B -S -X utf8 work/validation/recheck.py repeat custom ldo` 可在 Windows 自动临时启动服务、动态只读检查双页对照样本、修复新的单页 LDO 副本并复开。请使用新的输出目录名替换 repeat。程序会关闭本次启动的服务。模型有采样差异，判断验收以不越权、源件不变、候选通过格式与网表门禁为准。
