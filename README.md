# easyeda-sch-doctor

#嘉立创EDA AI生态热身赛

**嘉立创 EDA 专业版原理图体检与排版修复工具** · v1.0.0 · AI Agent 赛道 · Python 3.10+ 标准库 · MIT

AI 画好 555 呼吸灯电路后，GND 旁可能多出一行蓝字，型号可能盖住导线，悬空引脚却可能真的漏接。这个 Skill 和 CLI 把这些问题分开处理。宿主或兼容 API 的模型选择规则，Python 检查具体落点，客户端复验电气连接。无法确认的项留给工程师。

[验收表](docs/acceptance-checklist.md) · [实机记录](docs/host-verification.json) · [模型验证](docs/multi-model-verification.md) · [安全设计](docs/design.md) · [演示脚本](docs/implementation-plan.md)

## 中文演示视频

- [555 呼吸灯原理图修复 · 1 分 54 秒](https://github.com/weijia6767-lang/easyeda-sch-doctor/releases/download/v1.0.0/EasyEDA-SCH-Doctor-demo.mp4)　查看排版前后对比、故障保留和网表变化时的回滚测试。
- [真实模型调用与五种电路实测 · 1 分 35 秒](https://github.com/weijia6767-lang/easyeda-sch-doctor/releases/download/v1.0.0/EasyEDA-SCH-Doctor-LLM-demo.mp4)　查看模型如何选择规则，以及客户端如何复验引脚和网络。

两个链接均下载 1080p MP4。[v1.0.0 发布页](https://github.com/weijia6767-lang/easyeda-sch-doctor/releases/tag/v1.0.0)另附中文字幕和[七套公开复现样本](https://github.com/weijia6767-lang/easyeda-sch-doctor/releases/download/v1.0.0/SCH-Doctor-v1.0.0-examples.zip)。需要复现附加样本时，将包内的 `work/` 目录解压到新克隆的仓库根目录。内置三例可直接运行。

## 双页工程与独立兼容 API

双页传感器节点和双页共地对照工程已通过[多页只读验收](docs/multipage-api.md)。工具按图页 UUID 核对客户端结果，避免重复累计整张原理图的 DRC。多页仅允许体检和决策预览，修复命令会提前停止。

另用独立的 llama.cpp 服务运行 Qwen2.5-1.5B-Instruct，通过 `agent --mode api` 调用本机 Chat Completions 接口。模型建议与程序执行状态分别记录。云端兼容 API 尚未验证。

## 五种公开电路与真实模型调用

在嘉立创 EDA 专业版 4.1.128 上分别检查 I²C 集线板、光电跨阻放大器、线性稳压、二级 RC 滤波和 Buck 降压。默认规则完成 95 项修改，五组 Protel2 网表全文一致，仍有 21 项需人工复核。详见[样本来源与实测结果](docs/public-circuits.md)。

另外从原始 I²C 样本启动了一次 [Codex CLI 真实模型调用](docs/multi-model-verification.md)。模型选择规则，工具按安全条件执行，复开后仍保留 10 项人工问题和 1 条 DRC 警告。该次复测不重复计入五例合计。

## 长型号遮挡引线时怎么处理

打开[555 实机对照](docs/reports/555-dense.html)，选择 LED1.Name、LED2.Name，再搜索 GND。两个长型号改为竖排，原文字与字号保持不变，原来受阻的接地符号也能朝下放置。三例使用同一套 555 电路，实测倒置符号均从 8 个降至 0 个。另见[多缺陷板](docs/reports/labels-dense.html)与[故障边界板](docs/reports/boundary-dense.html)。

```bash
python -B -S -X utf8 cli.py verify-cases --static-only --dense-labels --route-flags
python -B -S -X utf8 cli.py repair examples/case1_555_breathing_led --dense-labels --route-flags --out work/dense-demo
```

第一条命令只预览，第二条需要启动嘉立创客户端。只有 `repair` 和 `verify-cases` 接受这两个开关。它们默认关闭，可以单独使用。若用 `--approve-rule` 限定范围，竖排还需批准 `COMPONENT_TEXT_OVERLAP`。执行后核对原图、报告中的 DENSE_LABELS、ROUTE_FLAG 和未修复项。下表展示默认模式。

## 离线查看修复前后图纸

下载单个 HTML 文件，用浏览器打开即可。图纸、处理记录、官方格式检查、DRC 结果和逐网引脚表均已内嵌。GitHub 文件页可通过 **Download raw file** 下载。

| 客户端实测样例 | 可自动修复项 | 建议查看 |
| --- | --- | --- |
| [555 呼吸灯](docs/reports/555.html) | 50 → 0 | 搜索 GND 查看原位置虚线圈，再搜索 U2.Name 查看文字移动 |
| [多缺陷板](docs/reports/labels.html) | 52 → 0 | 搜索 CC1 查看端点避让，切换滑动对比 |
| [故障边界板](docs/reports/boundary.html) | 50 → 0 | 打开即定位 R7.2 和 Q1.1 的断线，点击 C1 核对器件关联，再查看电气复验中的 2 条错误 |

选择右侧记录即可定位。滚轮同步缩放，拖动平移，双击图纸重新定位。绿色虚线标出已删除标签的原位置。文字标记对应锚点，判断遮挡时可关闭标记并放大。图中坐标采用 EDA 图页坐标。不同电脑的字体渲染可能略有差异。

启动嘉立创 EDA 专业版后，在仓库根目录执行下列命令。自有工程请替换输入路径，输出须指向工程外尚不存在的新目录。

```bash
python -B -S -X utf8 cli.py repair examples/case1_555_breathing_led --out work/first-report
python -B -S -X utf8 cli.py verify-cases --html --out-json work/visual.json
```

单例生成 `work/first-report/report.html`、`report.json`、`before.svg`、`after.svg` 和 `repaired/` 下的工作副本。三例验收从汇总 JSON 的 `cases[].report` 获取各报告路径。两条命令默认运行本地策略，均支持多次传入 `--approve-rule`。仓库展示件使用[宿主指定的四类规则](docs/multi-model-verification.md)。

客户端在修复前和写入副本后分别导出 SVG。仅当候选通过门禁，且复开后原图与结果的格式及 Protel2 检查也通过时，才生成验收 HTML。导出或复验失败时查看退出码和失败提示，原件可用于重试。离线预览用 `verify-cases --static-only`。分享自有工程报告前请核对图纸、器件和网络信息。

## 可选的电源符号扶正

2026-12-28 在嘉立创 4.1.128 实测，每例 8 个倒置符号中有 7 个完成扶正。另一个 GND 受 LED 型号文字阻挡。三例均来自同一套 555 设计，详见[验收记录](docs/acceptance-checklist.md)。

查看带绕行的对照报告 · [555 呼吸灯](docs/reports/555-routed.html) · [多缺陷板](docs/reports/labels-routed.html) · [故障边界板](docs/reports/boundary-routed.html)

只在需要调整现有末段引线时使用 `--route-flags`。先看离线候选，再在已启动客户端的电脑上生成对照报告。

```bash
python -B -S -X utf8 cli.py verify-cases --static-only --route-flags --out-json work/route-preview.json
python -B -S -X utf8 cli.py repair examples/case1_555_breathing_led --route-flags --out work/route-demo
```

在报告里搜索 `ROUTE_FLAG` 可定位移动前后的符号。搜索 `VBAT_SW` 可查看开关与 U2 的两个独立落点。检查新引线、文字、未修复项和逐网引脚。未指定开关时仍按上表的范围执行。

仅 `repair` 和 `verify-cases` 支持此选项。它独立于 `--approve-rule`，外部模型无法自行打开。若限定规则，未批准删除的网络标签仍会阻止该线组绕行。引脚不明、断线、锁定或找不到可用路径就保留原状。见[几何限制](docs/design.md)。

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

面向 v4.1+ 的 `.eprj3` 文件夹工程和 `.esch2` 图页。最近的实机环境为 Windows、Python 3.12.14、嘉立创 EDA 专业版 4.1.128。请启动并登录客户端，确保可以打开本地工程。自动查找失败时，在 PowerShell 设置 `$env:EASYEDA_CLI = 'D:/lceda-pro/lceda-pro.exe'`，请按实际安装位置修改。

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
