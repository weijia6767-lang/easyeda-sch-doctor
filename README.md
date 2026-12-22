# easyeda-sch-doctor

#嘉立创EDA AI生态热身赛

**嘉立创 EDA 专业版原理图体检与排版修复工具** · AI Agent 赛道 · Python 3.10+ 标准库 · MIT

AI 画好 555 呼吸灯电路后，GND 旁可能多出一行蓝字，型号可能盖住导线，悬空引脚却可能真的漏接。这个 Skill 和 CLI 把这些问题分开处理。宿主或兼容 API 的模型选择规则，Python 检查具体落点，客户端复验电气连接。无法确认的项留给工程师。

[验收表](docs/acceptance-checklist.md) · [实机记录](docs/host-verification.json) · [模型验证](docs/multi-model-verification.md) · [安全设计](docs/design.md) · [演示脚本](docs/implementation-plan.md)

## 从克隆到第一次体检

```bash
git clone https://github.com/weijia6767-lang/easyeda-sch-doctor.git
cd easyeda-sch-doctor
python -B -S -X utf8 -m unittest discover -s tests -v
python -B -S -X utf8 cli.py verify-cases --static-only --out-json work/preview.json
```

不需要 pip、密钥或客户端。若系统只提供 `python3`，请替换命令名。想看单张图的问题位置，可执行下列命令并打开 `work/audit.md`。

```bash
python -X utf8 cli.py audit examples/case3_boundary_fault_board --static-only --out-md work/audit.md
```

离线预览会在临时副本上试排。验收报告的 `after_auto` 指候选图页中的剩余可修项。离线 `passed` 只代表静态条件通过，网表、格式、DRC 字段为 null。未连接客户端时无法确定真实悬空脚。

## 在嘉立创 EDA 中复现

面向 v4.1+ 的 `.eprj3` 文件夹工程和 `.esch2` 图页。实机环境为 Windows、Python 3.12.10、嘉立创 EDA 专业版 4.1.128。请启动并登录客户端，确保可以打开本地工程。自动查找失败时，在 PowerShell 设置 `$env:EASYEDA_CLI = 'D:/lceda-pro/lceda-pro.exe'`，请按实际安装位置修改。

```bash
python -B -S -X utf8 cli.py verify-cases --out-json work/verify.json
```

执行时会短暂打开多个编辑器会话。每次都在 `work/verify/run-*/` 创建独立副本，路径见 JSON 的 `run_dir`。可分别打开 `examples/` 下的原图与该目录中同名工程对比。若本地工程位置有限制，工具会临时复制到客户端的工程目录。结果要求三例均通过，失败返回非零退出码。详细位置与人工建议见 `review`，修改记录见 `actions`。

| 样例 | 要复核的变化 | 预期保留 |
| --- | --- | --- |
| [555 呼吸灯](examples/case1_555_breathing_led/) | 删除冗余 NET，调整 TRI_WAVE 和器件文字 | 不强行扶正受阻的 GND、VBAT_SW 等符号 |
| [多缺陷板](examples/case2_lint_defects_board/) | 处理 CC1 端点遮挡及有安全落点的 CHRG、STDBY 标签 | 无安全位置的标注进入人工清单 |
| [故障边界板](examples/case3_boundary_fault_board/) | 同步清理可修项，网表与原有故障板保持等价 | C1 缺器件与封装、真实断线，复开仍有 2 条 DRC 错误 |

三例共用一套 555 设计，分别测试正常输入、人为排版缺陷与电气故障。目标为每例 `after_auto=0`、`format_ok=true`、`netlist_equivalent=true`。人工项仍需处理。网表等价只能证明本次检查覆盖的连接与器件记录未变，不能证明原电路可用。

## 用在自己的工作副本上

保存原件，复制完整工程至 `work/board`，关闭正在编辑该副本的窗口。先看计划，再执行获准的规则。

```bash
python -X utf8 cli.py agent work/board --mode host --out-json work/plan.json
python -X utf8 cli.py agent work/board --mode host --approve-rule REDUNDANT_WIRE_NET --apply --out-json work/result.json
python -X utf8 cli.py audit work/board --out-md work/after.md
```

- **接入宿主**时把含 [SKILL.md](SKILL.md)、cli.py、src 和 examples 的完整仓库放进宿主支持的技能目录。宿主读取问题并通过可重复的 `--approve-rule` 筛选规则。不传该选项时采用本地可修白名单。单独运行 host 不会调用云端模型。
- **接入模型 API**请看[命令和数据范围](docs/multi-model-verification.md)。模型只能缩小可修范围。没有批准任何规则时不要加 `--apply`。
- **写入范围**为单入口、单图页工程。`fix` 与 `agent --apply` 通过前后格式、网表和新增 DRC 错误检查后会更新指定工作副本。需要只读预览时用 `fix --dry-run` 或 `--static-only`。发生异常或检查不通过时丢弃候选，查看 `reason`。不自动补线、补封装、加 NC 或修改 PCB。
- **人工复核**仍需检查文字实际渲染、复杂旋转、镜像、图框边界与受阻引线。这里的文字范围是几何估算。多图页仅提供体检，未验证跨页修复、仿真或实物性能。
